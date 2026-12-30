// Runtime integration for public, chosen items. The original client owns
// distribution, mirror selection, validation and its content-addressed cache.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;
using OurTaiko.Online;
using UnityEngine;

namespace OurTaiko
{
    public sealed partial class OurTaikoCapture
    {
        static async Task RequireItem(string root, string hash, string path, long size, CancellationToken cancel)
        {
            const int most = 8 << 20;
            if (!ObjectCache.ValidHash(hash) || size < 0 || size > most ||
                (path != "3dchara/items/" + hash + ".glb" &&
                 path != "3dchara/items/" + hash + ".png" &&
                 path != "3dchara/items/" + hash + ".otanim" &&
                 path != NameplateDownloads.Folder + hash + ".otanim"))
                throw new InvalidDataException("Invalid wardrobe item");
            string local = ObjectCache.PathOf(root, hash);
            if (ObjectCache.Matches(local, hash))
            {
                File.SetLastWriteTimeUtc(local, DateTime.UtcNow);
                return;
            }
            var address = await Distribution.LocateAsync(path, cancel: cancel);
            // Leave time for one retry within the shared deadline. A mirror
            // failure already falls back through the game's Distribution API.
            Task<byte[]> Read(string url, CancellationToken token) =>
                size == 0 ? ObjectCache.FetchAsync(url, hash, most, null, token)
                          : ObjectCache.FetchAsync(url, size, hash, null, token);

            using var first = CancellationTokenSource.CreateLinkedTokenSource(cancel);
            first.CancelAfter(TimeSpan.FromSeconds(7));
            byte[] data;
            try
            {
                data = await Distribution.FetchAsync(address,
                    url => Read(url, url == address.Url ? first.Token : cancel), cancel);
            }
            catch (OperationCanceledException) when (address.Fallback == null && !cancel.IsCancellationRequested)
            {
                data = await Read(address.Url, cancel);
            }
            ObjectCache.Store(local, data);
        }

        static async Task PrepareAppearance(JObject appearance)
        {
            string root = (string)appearance?["onlineRoot"];
            if (string.IsNullOrEmpty(root)) return;
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(20));
            var requests = new List<Task>();
            foreach (var file in appearance["files"] as JArray ?? new JArray())
            {
                var path = (string)file["path"];
                if (path != null)
                    requests.Add(RequireItem(root, (string)file["sha256"], path, (long)file["size"], timeout.Token));
            }
            foreach (string hash in appearance["plateFiles"] as JArray ?? new JArray())
                requests.Add(RequireItem(root, hash, NameplateDownloads.Folder + hash + ".otanim", 0, timeout.Token));
            await Task.WhenAll(requests);
        }

        // A short-lived fitting session. Each change produces exactly one
        // still. Waiting for an atomic request keeps idle GPU/CPU use low.
        IEnumerator Run(PlayScene scene, string jobPath)
        {
            var input = ReadJob(jobPath);
            bool preview = (bool?)input["preview"] == true;
            string dir = Path.GetDirectoryName(jobPath);
            string next = Path.Combine(dir, "next.json");
            string stop = Path.Combine(dir, "close");
            if (preview)
            {
                AudioListener.volume = 0;
                QualitySettings.vSyncCount = 0;
                Application.targetFrameRate = 30;
                if (Camera.main != null) Camera.main.enabled = false;
            }
            while (true)
            {
                var appearance = (JObject)input["appearance"];
                var preparation = PrepareAppearance(appearance);
                while (!preparation.IsCompleted) yield return null;
                if (preparation.IsFaulted || preparation.IsCanceled)
                    File.WriteAllText(Path.Combine(dir, "asset-error"), "unavailable");
                preparation.GetAwaiter().GetResult();
                var action = preview ? Preview(scene, appearance, jobPath) : Render(scene, input);
                while (action.MoveNext()) yield return action.Current;
                if (!preview) yield break;
                File.WriteAllText(Path.Combine(dir, "ready"), "");
                var deadline = Time.realtimeSinceStartupAsDouble + 18;
                while (!File.Exists(next))
                {
                    if (File.Exists(stop) || Time.realtimeSinceStartupAsDouble >= deadline) yield break;
                    yield return new WaitForSecondsRealtime(0.04f);
                }
                input = ReadJob(next);
                File.Delete(next);
            }
        }
    }
}
