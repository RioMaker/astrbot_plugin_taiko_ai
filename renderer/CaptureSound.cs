// One playback pass, driven by the replay clock instead of the wall clock.
// No individual sounds are read or exported by this component.
using System;
using System.IO;
using ManagedBass;
using ManagedBass.Mix;
using UnityEngine;

namespace OurTaiko
{
    internal sealed class CaptureSound
    {
        const int Rate = 44100;
        const int Stride = 2 * sizeof(short);
        readonly TaikoReplay job;
        readonly int mixer, block;
        readonly byte[] pcm;
        readonly float[] scratch;
        int presses, frames, samples, used;
        bool ended, audible;

        // Run before AudioEngine.Bootstrap. The game has its own silent
        // device for hosts without audio hardware. Use it for every export.
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)]
        static void SilentDevice()
        {
            if (Array.IndexOf(Environment.GetCommandLineArgs(), "-taikoJob") >= 0)
                AudioEngine.SimulateDeviceFailure = true;
        }

        internal CaptureSound(PlayScene scene, TaikoReplay job)
        {
            if (scene.hitAudio == null || Rate % job.fps != 0 || !BitConverter.IsLittleEndian)
                throw new InvalidOperationException("Missing native hit bus or unsupported sound format");
            this.job = job;
            block = Rate / job.fps;
            pcm = new byte[block * Stride];
            scratch = new float[block * 2];

            // The dedicated process owns this AudioEngine until it exits. Put
            // its buses on a decode-only output before PlayerLane prepares its
            // voices. The engine releases the output with the rest of BASS.
            var engine = AudioEngine.EnsureInstance();
            if (!engine.Available || !engine.Silent || engine.Mixer != 0)
                throw new InvalidOperationException("Native output unavailable or already routed");
            var bus = AudioBus.Get(scene.hitAudio);
            bus.Release();
            mixer = BassMix.CreateMixerStream(Rate, 2, BassFlags.Float | BassFlags.Decode | BassFlags.MixerNonStop);
            if (mixer == 0) throw new InvalidOperationException("Capture mixer: " + Bass.LastError);

            // NativeAudioSample selects its mixer path by the backend tag.
            // No WASAPI/ASIO device or callback is created. Version 1.0.4
            // exposes these output properties with private setters.
            typeof(AudioEngine).GetProperty(nameof(AudioEngine.Mixer)).SetValue(engine, mixer);
            typeof(AudioEngine).GetProperty(nameof(AudioEngine.MixingMatrix))
                .SetValue(engine, AudioEngine.CreateMixingMatrix(2));
            typeof(AudioEngine).GetProperty(nameof(AudioEngine.Backend))
                .SetValue(engine, AudioBackend.BassWASAPI);
            scene.hitAudio.mute = false;
        }

        // ReplayHit submits each press at its own timestamp. Split a video
        // frame at those timestamps so two rapid strokes keep their spacing.
        internal void Advance(PlayerLane lane, double time)
        {
            while (presses < job.milliseconds.Length)
            {
                double at = job.milliseconds[presses] / 1000;
                if (at > time) break;
                Through((int)Math.Round((job.lead + at) * Rate));
                lane.Advance(at);
                int consumed = job.milliseconds.Length - lane.Replay.Remaining;
                if (consumed <= presses) throw new InvalidDataException("Replay clock did not advance");
                presses = consumed;
            }
            Through(frames * block);
            lane.Advance(time);
        }

        void Through(int target)
        {
            if (target <= samples) return;
            int count = (target - samples) * 2;
            int bytes = count * sizeof(float);
            if (used + count * sizeof(short) > pcm.Length || Bass.ChannelGetData(mixer, scratch, bytes) != bytes)
                throw new InvalidOperationException("Incomplete game audio: " + Bass.LastError);
            // Leave headroom for overlapping strokes, combo calls and the
            // optional accompaniment that the plugin adds after capture.
            for (int i = 0; i < count; ++i)
            {
                short value = (short)Math.Round(Math.Clamp(scratch[i] * 0.45f, -1f, 1f) * 32767);
                pcm[used++] = (byte)value;
                pcm[used++] = (byte)(value >> 8);
                audible |= value != 0;
            }
            samples = target;
        }

        void Flush(BinaryWriter writer)
        {
            if (used != pcm.Length) throw new InvalidDataException("Incomplete sound frame");
            writer.Write(pcm);
            used = 0;
        }

        // A frame's samples are complete when the next replay tick arrives.
        // Send them immediately before its RGB successor, with no RGB copy.
        internal void WriteFrame(BinaryWriter writer, byte[] pixels)
        {
            if (!ended && frames > 0) Flush(writer);
            writer.Write(pixels);
            if (ended) writer.Write(pcm);
            else frames++;
        }

        internal void EndPlay(BinaryWriter writer)
        {
            Through(frames * block);
            Flush(writer);
            if (presses > 0 && !audible) throw new InvalidDataException("Silent native hit bus");
            Array.Clear(pcm, 0, pcm.Length);
            ended = true;
        }
    }
}
