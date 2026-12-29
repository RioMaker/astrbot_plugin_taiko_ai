// Install in Assets/OurTaiko/Runtime/Play of a dedicated OurTaikoPlay build.
// The scene owns all graphics. Only raw frames and the local result leave the player.
using System;
using System.Collections;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace OurTaiko
{
    public sealed class OurTaikoCapture : MonoBehaviour
    {
        TcpClient connection;
        Texture2D screen;
        bool failed;
        RenderTexture target;

        // Unity's windowless desktop player has a default 640 x 480 backbuffer.
        // Keep the scene's own cameras and UI, directing them into a 16:9 target.
        void BindCamera(Scene active, TaikoReplay job)
        {
            if (!Application.isBatchMode) return;
            if (target == null)
            {
                target = new RenderTexture(job.width, job.height, 24, RenderTextureFormat.ARGB32);
                if (!target.Create()) throw new InvalidOperationException("No capture render target");
            }
            var camera = Camera.main;
            if (camera == null) throw new InvalidOperationException("Scene camera missing");
            camera.targetTexture = target;
            camera.aspect = (float)job.width / job.height;
            foreach (var go in active.GetRootGameObjects())
            foreach (var canvas in go.GetComponentsInChildren<Canvas>(true))
            {
                if (!canvas.isRootCanvas || canvas.renderMode == RenderMode.WorldSpace) continue;
                if (canvas.renderMode == RenderMode.ScreenSpaceOverlay)
                {
                    canvas.renderMode = RenderMode.ScreenSpaceCamera;
                    canvas.planeDistance = 1;
                }
                canvas.worldCamera = camera;
                if (canvas.TryGetComponent<UnityEngine.UI.CanvasScaler>(out var scaler))
                {
                    scaler.uiScaleMode = UnityEngine.UI.CanvasScaler.ScaleMode.ConstantPixelSize;
                    scaler.scaleFactor = job.width / 1920f;
                }
            }
            Canvas.ForceUpdateCanvases();
        }

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Register()
        {
            var args = Environment.GetCommandLineArgs();
            int arg = Array.IndexOf(args, "-taikoJob");
            if (arg < 0 || arg + 1 >= args.Length)
            {
#if TAIKO_OFFLINE_CLOCK
                Application.Quit(2);
#endif
                return;
            }
            Application.runInBackground = true;
            SceneManager.sceneLoaded += StartCapture;

            void StartCapture(Scene scene, LoadSceneMode _)
            {
                // A full player begins in Presented. Do not start catalog sync, account
                // selection or the intro sound for an offline export.
                if (scene.name == "Presented")
                {
                    var intro = FindAnyObjectByType<PresentedScene>();
                    if (intro != null) intro.enabled = false;
                    SceneManager.LoadSceneAsync("Play.Single", LoadSceneMode.Single);
                    return;
                }
                SceneManager.sceneLoaded -= StartCapture;
                var play = FindAnyObjectByType<PlayScene>();
                if (scene.name != "Play.Single" || play == null)
                {
                    Application.Quit(2);
                    return;
                }
                // Do not run the normal menu, audio clock, live input or online result path.
                play.enabled = false;
                var capture = new GameObject("OurTaikoCapture").AddComponent<OurTaikoCapture>();
                DontDestroyOnLoad(capture.gameObject);
                capture.StartCoroutine(capture.Watch(capture.Render(play, args[arg + 1])));
            }
        }

        IEnumerator Watch(IEnumerator render)
        {
            while (true)
            {
                bool more;
                try { more = render.MoveNext(); }
                catch (Exception e)
                {
                    Debug.LogException(e);
                    failed = true;
                    break;
                }
                if (!more) break;
                yield return render.Current;
            }
            connection?.Close();
            if (screen != null) Destroy(screen);
            if (target != null)
            {
                if (Camera.main != null) Camera.main.targetTexture = null;
                target.Release();
                Destroy(target);
            }
            Application.Quit(failed ? 3 : 0);
        }

        static void SetupHud(TaikoReplay job)
        {
            foreach (var counter in FindObjectsByType<FpsCounter>())
            {
                var group = counter.transform.parent;
                (group != null && group.name == "FpsPanel" ? group.gameObject : counter.gameObject).SetActive(false);
            }
            foreach (var plate in FindObjectsByType<NameplateView>())
                if (plate.seat == 0) plate.Pin(new PlayerInfo { name = job.level, title = "TaikoLab" }, 0);
        }

        IEnumerator Render(PlayScene scene, string jobPath)
        {
            var job = JsonUtility.FromJson<TaikoReplay>(File.ReadAllText(jobPath));
            if (job.fps != 30 && job.fps != 60 || job.width != 1280 || job.height != 720)
                throw new InvalidDataException("Invalid capture format");
            connection = new TcpClient { NoDelay = true, SendTimeout = 30000 };
            connection.Connect(IPAddress.Loopback, job.port);
            var writer = new BinaryWriter(connection.GetStream());
            bool animated = job.outroFrames > 0;
            writer.Write(Encoding.ASCII.GetBytes(job.token + (animated ? "+" : "\n")));
            Time.captureFramerate = job.fps;
            QualitySettings.vSyncCount = 0;
#if TAIKO_OFFLINE_CLOCK
            Application.targetFrameRate = -1;
#else
            Application.targetFrameRate = job.fps;
#endif
            if (!Application.isBatchMode) Screen.SetResolution(job.width, job.height, false);
            AudioListener.volume = 0f;
            if (scene.hitAudio != null) scene.hitAudio.mute = true;
            if (scene.music != null) scene.music.mute = true;
            BindCamera(scene.gameObject.scene, job);
            if (!Application.isBatchMode) PlayfieldMask.Cover(scene);
            SetupHud(job);
            scene.pausePanel.SetActive(false);
            scene.resultPanel.SetActive(false);
            scene.pauseButton.gameObject.SetActive(false);
            if (scene.drumPad != null) scene.drumPad.gameObject.SetActive(false);
            if (scene.kusudama != null) scene.kusudama.ResetDisplay();
            scene.title.richText = false;
            scene.title.text = job.title;
            scene.subtitle.richText = false;
            scene.subtitle.text = job.subtitle ?? "";
            var session = job.Open(out ReplayFeed feed);
            var lane = new PlayerLane(scene, 0, scene.firstLane, new PlayOptions(), false,
                                      new Online.PlayRecord()) { Replay = feed };
            var lanes = new[] { lane };
            SongClock clock = CaptureClock.Of(scene);
            clock.Start(0, job.lead);
            lane.Prepare(session);
            if (scene.stage != null)
            {
#if TAIKO_OFFLINE_CLOCK
                scene.stage.Setup("", new System.Random(job.seed));
#else
                scene.stage.Setup("");
#endif
            }
            var end = new WaitForEndOfFrame();
            yield return null;
            yield return end;
            Debug.Log($"Capture: {scene.gameObject.scene.name}, {job.width} x {job.height}, {job.fps} fps, batch={Application.isBatchMode}");
            if (target == null && (Screen.width != job.width || Screen.height != job.height))
                throw new InvalidOperationException("Use a 1280 x 720 player window");
            screen = new Texture2D(job.width, job.height, TextureFormat.RGB24, false);
            var pixels = new byte[job.width * job.height * 3];
            var rect = new Rect(0, 0, job.width, job.height);
            void SendFrame()
            {
                var previous = RenderTexture.active;
                if (target != null)
                {
                    Canvas.ForceUpdateCanvases();
                    Camera.main.Render();
                    RenderTexture.active = target;
                }
                try { screen.ReadPixels(rect, 0, 0, false); }
                finally { RenderTexture.active = previous; }
                screen.GetRawTextureData<byte>().CopyTo(pixels);
                writer.Write(pixels);
            }

            for (int i = 0; i < job.frames; i++)
            {
                yield return null;
                clock.Update((double)i / job.fps);
                double t = job.TimeAt(i);
                lane.Advance(t);
                lane.ShowVisuals(t, t, false, false);
                if (scene.kusudama != null) scene.kusudama.ShowTime(t);
                if (scene.stage != null) scene.stage.Show(t, lanes);
                yield return end;
                SendFrame();
            }
            var score = new TaikoReplay.Score(session);
            var result = PlayResult.From(session, "", true);
            result.Title = job.title.Replace("<", "＜").Replace(">", "＞");
            result.Subtitle = job.level;
            lane.Release();

            // ShowResult(PlayResult) carries no completed song or record to the
            // score store. The board uses exactly the session just captured.
            ResultScene board = null;
            void BindResult(Scene loaded, LoadSceneMode _)
            {
                if (loaded.name != SceneSwitcher.ResultScene) return;
                board = FindAnyObjectByType<ResultScene>();
                if (board == null) return;
                BindCamera(loaded, job);
                board.bgm.clip = null;
                board.bgm.mute = board.sfx.mute = board.loop.mute = board.voice.mute = true;
                SetupHud(job);
            }
            var switcher = SceneSwitcher.EnsureInstance();
            SceneManager.sceneLoaded += BindResult;
            try
            {
                switcher.ShowResult(result);
                while (switcher.IsSwitching || board == null) yield return null;
            }
            finally { SceneManager.sceneLoaded -= BindResult; }
            if (board.Result != result) throw new InvalidOperationException("Result scene did not receive the replay");
            while (!board.Sequence.CanSkip) yield return null;
            if (!board.Sequence.Skipped && !board.IsSettled) board.Don();
            while (!board.IsSettled) yield return null;
            int shown = animated ? job.outroFrames : 1;
            for (int i = 0; i < shown; i++)
            {
                yield return end;
                SendFrame();
                if (i + 1 < shown) yield return null;
            }
            var bytes = Encoding.UTF8.GetBytes(JsonUtility.ToJson(score));
            writer.Write(bytes.Length);
            writer.Write(bytes);
            writer.Flush();
        }
    }
}
