using System;
using System.IO;
using UnityEditor;
using UnityEditor.Build.Reporting;

namespace AstrBotTaiko
{
    public static class BuildOurTaikoCapture
    {
        public static void Run()
        {
            var target = EditorUserBuildSettings.activeBuildTarget;
            string suffix = target switch {
                BuildTarget.StandaloneOSX => ".app",
                BuildTarget.StandaloneWindows64 => ".exe",
                BuildTarget.StandaloneLinux64 => "",
                _ => throw new ArgumentException("A desktop build target is required.")
            };
            var output = Environment.GetEnvironmentVariable("TAIKO_CAPTURE_OUTPUT");
            if (String.IsNullOrEmpty(output)) throw new ArgumentException("Output directory missing");
            var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions {
                scenes = new[] { "Assets/Scenes/Play/Play.Single.unity", "Assets/Scenes/Result/Result.Enso.unity" },
                locationPathName = Path.Combine(output, "OurTaikoCapture" + suffix),
                target = target,
                options = BuildOptions.StrictMode
            });
            if (report.summary.result != BuildResult.Succeeded)
                throw new InvalidOperationException("OurTaikoCapture build failed: " + report.summary.result);
        }
    }
}
