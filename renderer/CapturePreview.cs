// A single still from the installed player's native outfit viewer.
using System.Collections;
using System.IO;
using Newtonsoft.Json.Linq;
using OurTaiko.Chara;
using UnityEngine;

namespace OurTaiko
{
    public sealed partial class OurTaikoCapture
    {
        const int PreviewSize = 384;
        const int PreviewLayer = 30;

        // Measure the dressed model in its fixed pose, including its backdrop
        // and the companion (a child of DonView, outside the model's bounds).
        static void FitPreview(DonView view)
        {
            var model = view.Chara;
            var bounds = model.Covered;
            if (bounds.width <= 0 || bounds.height <= 0)
                throw new InvalidDataException("The selected outfit has no visible model");
            void Include(Rect part)
            {
                bounds.min = Vector2.Min(bounds.min, part.min);
                bounds.max = Vector2.Max(bounds.max, part.max);
            }
            if (model.HasBackground) Include(model.BackgroundCovered);
            var rect = (RectTransform)view.transform;
            Vector2 origin = new Vector2(rect.anchoredPosition.x, -rect.anchoredPosition.y);
            foreach (RectTransform item in rect)
            {
                var center = origin + Vector2.Scale(item.anchoredPosition, new Vector2(1, -1));
                Include(new Rect(center - item.rect.size * .5f, item.rect.size));
            }

            float fit = PreviewSize * .89f / Mathf.Max(bounds.width, bounds.height);
            Vector2 feet = Vector2.one * (PreviewSize * .5f) + (origin - bounds.center) * fit;
            rect.pivot = new Vector2(feet.x / PreviewSize, 1 - feet.y / PreviewSize);
            view.MoveTo(feet.x, feet.y);
            view.drawScale *= fit;
            model.Dirty = true;
            view.Draw();
        }

        IEnumerator Preview(PlayScene scene, JObject appearance, string jobPath)
        {
            var look = ReadLook(appearance) ?? DonLook.Default();
            var root = new GameObject("Outfit preview", typeof(Camera));
            var camera = root.GetComponent<Camera>();
            camera.enabled = false;
            var output = RenderTexture.GetTemporary(PreviewSize, PreviewSize, 24, RenderTextureFormat.ARGB32);
            Texture2D image = null;
            try
            {
                camera.targetTexture = output;
                camera.orthographic = true;
                camera.clearFlags = CameraClearFlags.SolidColor;
                camera.backgroundColor = Color.clear;
                camera.cullingMask = 1 << PreviewLayer;
                camera.allowHDR = false;
                camera.allowMSAA = false;
                var sheet = new GameObject("Outfit", typeof(RectTransform), typeof(Canvas));
                sheet.layer = PreviewLayer;
                sheet.transform.SetParent(root.transform, false);
                var canvas = sheet.GetComponent<Canvas>();
                canvas.renderMode = RenderMode.ScreenSpaceCamera;
                canvas.worldCamera = camera;
                canvas.planeDistance = 1;
                var view = DonView.Create(canvas.transform, "Preview", PreviewSize * .5f, PreviewSize * .8f,
                    PreviewSize, PreviewSize);
                view.Clock = () => 0;
                view.drawScale = .5f;
                var model = view.Show(look, useSkinPose: true);
                model.SetFrozen(true);
                model.SetAnimProgress(0);
                yield return null;
                Canvas.ForceUpdateCanvases();
                view.Draw();
                FitPreview(view);
                Canvas.ForceUpdateCanvases();
                var previous = RenderTexture.active;
                try
                {
                    camera.Render();
                    RenderTexture.active = output;
                    image = new Texture2D(PreviewSize, PreviewSize, TextureFormat.RGBA32, false);
                    image.ReadPixels(new Rect(0, 0, PreviewSize, PreviewSize), 0, 0, false);
                }
                finally { RenderTexture.active = previous; }
                File.WriteAllBytes(Path.Combine(Path.GetDirectoryName(jobPath), "preview.png"), image.EncodeToPNG());
            }
            finally
            {
                root.SetActive(false);
                camera.targetTexture = null;
                RenderTexture.ReleaseTemporary(output);
                if (image != null) Destroy(image);
                Destroy(root);
            }
        }
    }
}
