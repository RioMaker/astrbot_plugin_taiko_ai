"""Mac companion. The cloud can request a known recording, never a path or a list.

Requires a configured Alibaba Cloud CLI and Workbench. This program is only run
on the computer holding the library. It never starts an inbound network service.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import shlex
import stat
import subprocess
import tempfile
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

if __package__:
    from .ese_link import LIFETIME, MAX_BYTES, private_write
else:
    from ese_link import LIFETIME, MAX_BYTES, private_write

CONFIG = Path.home() / "Library/Application Support/TaikoAI-ESE/link.json"
REQUEST = re.compile(
    rb"ese1 ([0-9a-f]{32}) (check|read) ([0-9a-f]{64}) ([1-9][0-9]{0,7})"
)


class Library:
    """Only regular, non-hidden OGG files below one administrator-selected directory."""

    def __init__(self, root):
        self.root = root.resolve(strict=True)
        if self.root == Path("/") or not self.root.is_dir():
            raise ValueError("请选择 ESE 曲库目录")
        self.sizes = {}
        self.expires = 0

    def index(self):
        sizes = {}
        for base, dirs, names in os.walk(self.root, followlinks=False):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in names:
                if name.startswith(".") or not name.lower().endswith(".ogg"):
                    continue
                p = Path(base) / name
                try:
                    info = p.lstat()
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_BYTES:
                    sizes.setdefault(info.st_size, []).append(p.relative_to(self.root))
        self.sizes = sizes
        self.expires = time.monotonic() + 300
        return sum(map(len, sizes.values()))

    def read(self, digest, size):
        if time.monotonic() >= self.expires:
            self.index()
        for rel in self.sizes.get(size, ()):
            try:
                # Open every component relative to the previous directory FD.
                # Never follow a swapped file or a directory symlink.
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                fd = os.open(self.root, flags)
                try:
                    for part in rel.parts[:-1]:
                        child = os.open(part, flags, dir_fd=fd)
                        os.close(fd)
                        fd = child
                    raw = os.open(
                        rel.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
                    )
                finally:
                    os.close(fd)
                with os.fdopen(raw, "rb") as f:
                    info = os.fstat(f.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_size != size:
                        continue
                    data = f.read(size + 1)
                if (
                    len(data) == size
                    and data.startswith(b"OggS")
                    and hashlib.sha256(data).hexdigest() == digest
                ):
                    return data
            except OSError:
                continue
        return None


def answer(cipher, lib, uid, token):
    request = cipher.decrypt(token, ttl=LIFETIME)
    match = REQUEST.fullmatch(request)
    if not match or match[1].decode() != uid or int(match[4]) > MAX_BYTES:
        raise ValueError("无效请求")
    data = lib.read(match[3].decode(), int(match[4]))
    payload = (b"yes" if match[2] == b"check" else data) if data else b"no"
    return cipher.encrypt(request + b"\n" + payload)


# Fixed commands on the already authorized ECS host. No shell input comes from
# a song, user, HTTP response or request file. Workbench selects one instance.
BASE = """
import os, sys, json, time, re, base64, secrets, hashlib
from pathlib import Path
os.umask(0o077)
mount = Path(sys.argv[1])
root = mount / "plugin_data" / "astrbot_plugin_taiko_ai"
assert mount.is_absolute() and root.resolve() == root and root.is_dir()
box = root / "ese-link"
key = box / "key"
"""
PAIR = """
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
public = serialization.load_der_public_key(base64.b64decode(sys.argv[3]))
box.mkdir(mode=0o700, exist_ok=True)
assert not box.is_symlink() and box.stat().st_mode & 0o077 == 0
secret = base64.urlsafe_b64encode(secrets.token_bytes(32))
wrapped = public.encrypt(secret, padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None))
with key.open("xb") as f:
    f.write(secret)
print(json.dumps({"sealed":base64.b64encode(wrapped).decode()}))
"""
CHECK = """
assert not box.is_symlink() and box.stat().st_mode & 0o077 == 0
assert not key.is_symlink() and key.is_file() and key.stat().st_size == 44
assert key.stat().st_mode & 0o077 == 0
assert hashlib.sha256(key.read_bytes()).hexdigest() == sys.argv[2]
"""
POLL = """
end = time.monotonic() + 45
update = 0
for p in box.iterdir():
    if re.fullmatch(r"[0-9a-f]{32}\\.(ask|reply|part|tmp|ack)", p.name):
        if time.time() - p.lstat().st_mtime > 150:
            p.unlink(missing_ok=True)
while time.monotonic() < end and key.is_file():
    if time.monotonic() >= update:
        fd = os.open(box/"online", os.O_CREAT|os.O_WRONLY|os.O_NOFOLLOW|os.O_NONBLOCK, 0o600)
        try:
            os.utime(fd)
        finally:
            os.close(fd)
        update = time.monotonic() + 3
    for p in box.glob("*.ask"):
        if not re.fullmatch("[0-9a-f]{32}", p.stem) or p.with_suffix(".reply").exists() or p.with_suffix(".ack").exists():
            continue
        try:
            if p.is_symlink() or not p.is_file() or p.stat().st_size > 512:
                continue
            value = p.read_text("ascii")
        except (OSError, ValueError):
            continue
        print(json.dumps({"uid":p.stem,"token":value,"box":str(box)}))
        sys.exit()
    time.sleep(0.35)
print("{}")
"""
ACCEPT = """
uid, expected = sys.argv[3:5]
assert re.fullmatch("[0-9a-f]{32}", uid)
p = box / (uid + ".ask")
live = (not p.is_symlink() and p.is_file() and p.stat().st_size <= 512
        and 0 <= time.time() - p.stat().st_mtime < 8
        and hashlib.sha256(p.read_bytes()).hexdigest() == expected)
if live:
    p.with_suffix(".ack").touch(exist_ok=False)
print(json.dumps({"accepted":live, "box":str(box)}))
"""
FINISH = """
uid, token = sys.argv[3:5]
assert re.fullmatch("[0-9a-f]{32}", uid)
part = box / (uid + ".part")
if token:
    with part.open("xb") as f:
        f.write(token.encode("ascii"))
assert not part.is_symlink() and part.is_file()
part.chmod(0o600)
if (box / (uid + ".ask")).is_file():
    part.replace(box / (uid + ".reply"))
else:
    part.unlink()
print("{}")
"""
UNPAIR = """
key.unlink()
(box / "online").unlink(missing_ok=True)
print("{}")
"""


def call(args, timeout=25):
    # Avoid echoing CLI messages, RPC credentials or encrypted content to logs.
    proc = subprocess.run(args, capture_output=True, timeout=timeout, check=False)
    if proc.returncode:
        raise RuntimeError(f"{args[0]} {args[1]} 请求失败")
    return proc.stdout


class Cloud:
    def __init__(self, cfg):
        self.instance = cfg["instance"]
        self.region = cfg["region"]
        self.container = cfg["container"]
        if not (
            re.fullmatch(r"i-[a-z0-9]+", self.instance)
            and re.fullmatch(r"[a-z0-9-]+", self.region)
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", self.container)
        ):
            raise ValueError("云端目标无效")
        self.target = [
            "--instance-id",
            self.instance,
            "--region",
            self.region,
            "--output",
            "json",
        ]
        self.ip = cfg.get("ipv4")
        self.key_id = (
            hashlib.sha256(cfg["key"].encode()).hexdigest() if "key" in cfg else None
        )

    def address(self):
        result = json.loads(
            call(
                [
                    "aliyun",
                    "ecs",
                    "DescribeInstances",
                    "--RegionId",
                    self.region,
                    "--InstanceIds",
                    json.dumps([self.instance]),
                ]
            )
        )
        (item,) = result["Instances"]["Instance"]
        ips = [
            item.get("EipAddress", {}).get("IpAddress"),
            *item.get("PublicIpAddress", {}).get("IpAddress", []),
        ]
        addresses = {
            str(ipaddress.IPv4Address(x))
            for x in ips
            if x and ipaddress.IPv4Address(x).is_global
        }
        if item["InstanceId"] != self.instance or len(addresses) != 1:
            raise ValueError("云端实例或公网地址不唯一")
        return addresses.pop()

    def verify(self):
        if not self.ip or self.address() != self.ip:
            raise PermissionError("云端 IPv4 已变化，已停止传输")

    def remote(self, action, *args):
        if not self.key_id and action != PAIR:
            raise PermissionError("未配对")
        script = BASE + (CHECK if self.key_id else "") + action
        command = (
            "mount=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination \"/AstrBot/data\"}}{{.Source}}{{end}}{{end}}' "
            + shlex.quote(self.container)
            + ") && "
        )
        command += (
            "python3 -I -c "
            + shlex.quote(script)
            + ' "$mount" '
            + shlex.join([self.key_id or "-", *args])
        )
        result = json.loads(
            call(
                [
                    "workbench",
                    "exec",
                    *self.target,
                    "--timeout",
                    "55",
                    "--command",
                    command,
                ],
                70,
            )
        )
        if result.get("exit_code") != 0:
            raise RuntimeError("无法访问已配对的插件目录")
        return json.loads(result["stdout"])

    def serve_once(self, lib, cipher):
        self.verify()
        job = self.remote(POLL)
        if not job:
            return False
        uid = job["uid"]
        folder = job["box"]
        if (
            not re.fullmatch(
                r"/(?:[a-zA-Z0-9_.-]+/)+plugin_data/astrbot_plugin_taiko_ai/ese-link",
                folder,
            )
            or ".." in Path(folder).parts
        ):
            raise ValueError("云端插件目录无效")
        self.verify()
        token = job["token"].encode("ascii")
        try:
            reply = answer(cipher, lib, uid, token)
        except (InvalidToken, ValueError):
            # Quarantine just this request instead of blocking the whole queue.
            self.remote(FINISH, uid, cipher.encrypt(b"").decode("ascii"))
            return False
        if len(reply) > 512:
            # Workbench upload may use temporary OSS storage. Only an encrypted
            # one-time response with no song name or directory is transferred.
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / (uid + ".part")
                private_write(path, reply)
                self.verify()
                ack = self.remote(ACCEPT, uid, hashlib.sha256(token).hexdigest())
                if not ack["accepted"] or ack["box"] != folder:
                    return False
                call(
                    [
                        "workbench",
                        "upload",
                        *self.target,
                        str(path),
                        folder + "/" + path.name,
                    ],
                    40,
                )
            self.remote(FINISH, uid, "")
        else:
            self.remote(FINISH, uid, reply.decode("ascii"))
        return True


def new_key(cloud):
    # Only the disposable public key and sealed response enter Workbench output.
    import base64

    private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    public = private.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    result = cloud.remote(PAIR, base64.b64encode(public).decode("ascii"))
    return private.decrypt(
        base64.b64decode(result["sealed"], validate=True),
        padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None),
    ).decode("ascii")


def pair(config, target, folder):
    if config.exists() or config.is_symlink():
        raise FileExistsError("已配对，请先解除旧连接")
    config.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    if config.parent.is_symlink() or config.parent.stat().st_mode & 0o077:
        raise PermissionError("请使用私有配置目录")
    lib = Library(folder)
    count = lib.index()
    if not count:
        raise ValueError("目录内没有可用的 OGG")
    source = json.loads(target.read_text())
    cfg = {k: source[k] for k in ("instance", "region", "container")}
    cloud = Cloud(cfg)
    cfg.update(ipv4=cloud.address(), root=str(lib.root))
    cfg.update(key=new_key(cloud))
    try:
        private_write(config, json.dumps(cfg).encode())
    except OSError:
        Cloud(cfg).remote(UNPAIR)
        raise
    print(f"已与一个 ECS 实例及单一公网 IPv4 配对，发现 {count} 个 OGG。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG)
    sub = parser.add_subparsers(dest="action", required=True)
    setup = sub.add_parser("pair")
    setup.add_argument("target", type=Path)
    setup.add_argument("folder", type=Path)
    sub.add_parser("serve")
    sub.add_parser("unpair")
    args = parser.parse_args()
    if args.action == "pair":
        return pair(args.config, args.target, args.folder)
    if args.config.is_symlink() or args.config.stat().st_mode & 0o077:
        raise PermissionError("请将配置权限设为 0600")
    with args.config.open() as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cfg = json.load(f)
        cloud = Cloud(cfg)
        cloud.verify()
        if args.action == "unpair":
            cloud.remote(UNPAIR)
            args.config.unlink()
            print("已解除配对。")
            return
        cipher = Fernet(cfg["key"].encode())
        lib = Library(Path(cfg["root"]))
        print(f"已就绪，索引 {lib.index()} 个 OGG。", flush=True)
        while True:
            try:
                cloud.serve_once(lib, cipher)
            except (
                KeyError,
                RuntimeError,
                ValueError,
                OSError,
                InvalidToken,
                subprocess.TimeoutExpired,
            ) as exc:
                print(f"连接异常（{type(exc).__name__}），30 秒后重试。", flush=True)
                time.sleep(30)


if __name__ == "__main__":
    try:
        main()
    except (
        KeyError,
        RuntimeError,
        ValueError,
        OSError,
        subprocess.TimeoutExpired,
    ) as exc:
        raise SystemExit(
            f"无法启动或解除连接（{type(exc).__name__}），请检查配对、权限及云端配置。"
        ) from None
