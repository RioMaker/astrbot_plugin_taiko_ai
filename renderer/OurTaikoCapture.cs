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

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Register()
        {
            var args = Environment.GetCommandLineArgs();
            int arg = Array.IndexOf(args, "-taikoJob");
            if (arg < 0 || arg + 1 >= args.Length) return;
            Application.runInBackground = true;
            SceneManager.sceneLoaded += StartCapture;

            void StartCapture(Scene scene, LoadSceneMode _)
            {
                SceneManager.sceneLoaded -= StartCapture;
                var play = FindAnyObjectByType<PlayScene>();
                if (scene.name != "Play.Single" || play == null)
                {
                    Application.Quit(2);
                    return;
                }
                // Do not run the normal menu, audio clock, live input or online result path.
                play.enabled = false;
                var capture = play.gameObject.AddComponent<OurTaikoCapture>();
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
            Application.Quit(failed ? 3 : 0);
        }

        IEnumerator Render(PlayScene scene, string jobPath)
        {
            var job = JsonUtility.FromJson<TaikoReplay>(File.ReadAllText(jobPath));
            if (job.fps != 30 && job.fps != 60 || job.width != 1280 || job.height != 720)
                throw new InvalidDataException("Invalid capture format");
            connection = new TcpClient { NoDelay = true, SendTimeout = 30000 };
            connection.Connect(IPAddress.Loopback, job.port);
            var writer = new BinaryWriter(connection.GetStream());
            writer.Write(Encoding.ASCII.GetBytes(job.token + "\n"));
            Time.captureFramerate = job.fps;
            QualitySettings.vSyncCount = 0;
            Application.targetFrameRate = job.fps;
            Screen.SetResolution(job.width, job.height, false);
            AudioListener.volume = 0f;
            scene.pausePanel.SetActive(false);
            scene.resultPanel.SetActive(false);
            scene.pauseButton.gameObject.SetActive(false);
            if (scene.drumPad != null) scene.drumPad.gameObject.SetActive(false);
            if (scene.kusudama != null) scene.kusudama.ResetDisplay();
            scene.title.richText = false;
            scene.title.text = job.title;
            scene.subtitle.text = job.level;
            var session = job.Open(out ReplayFeed feed);
            var lane = new PlayerLane(scene, 0, scene.firstLane, new PlayOptions(), false,
                                      new Online.PlayRecord()) { Replay = feed };
            var lanes = new[] { lane };
            SongClock clock = CaptureClock.Of(scene);
            clock.Start(0, job.lead);
            lane.Prepare(session);
            if (scene.stage != null) scene.stage.Setup("");
            var end = new WaitForEndOfFrame();
            yield return null;
            yield return end;
            if (Screen.width != job.width || Screen.height != job.height)
                throw new InvalidOperationException("Use a 1280 x 720 player window");
            screen = new Texture2D(job.width, job.height, TextureFormat.RGB24, false);
            var pixels = new byte[job.width * job.height * 3];
            var rect = new Rect(0, 0, job.width, job.height);
            void SendFrame()
            {
                screen.ReadPixels(rect, 0, 0, false);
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
            // The built-in scene panel is retained, with the recorded session's score.
            yield return null;
            scene.resultPanel.SetActive(true);
            scene.resultRestart.gameObject.SetActive(false);
            scene.resultBack.gameObject.SetActive(false);
            var text = scene.resultText;
            text.enableAutoSizing = true;
            text.fontSizeMin = 14;
            text.fontSizeMax = 44;
            int count = score.good + score.ok + score.miss;
            string grade = count == 0 ? "連打" : score.good == count ? "全良" :
                score.miss == 0 ? "フルコンボ" : score.clear ? "クリア" : "クリア失敗";
            text.text = $"{job.level}    {grade}    {score.points:N0} 点\n" +
                        $"良 {score.good}    可 {score.ok}    不可 {score.miss}\n" +
                        $"最大コンボ {score.best}    連打 {session.Rolls}    魂 {score.gauge}%";
            yield return end;
            SendFrame();
            var bytes = Encoding.UTF8.GetBytes(JsonUtility.ToJson(score));
            writer.Write(bytes.Length);
            writer.Write(bytes);
            writer.Flush();
            lane.Release();
        }
    }
}
