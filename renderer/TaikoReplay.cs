// Offline transport shared by the Unity player and the headless replay check.
using System;
using System.Collections.Generic;
using OurTaiko.Online;

namespace OurTaiko
{
    [Serializable]
    public sealed class TaikoReplay
    {
        public string token, title, course, chart, level, subtitle;
        public int port, fps, frames, width, height, notes, seed, outroFrames;
        public double lead;
        public double[] milliseconds;
        public int[] buttons;

        public double TimeAt(int index) => (double)index / fps - lead;

        public PlaySession Open(out ReplayFeed feed)
        {
            if (milliseconds.Length != buttons.Length || milliseconds.Length > 100000)
                throw new ArgumentException("Invalid recording");
            var record = new PlayRecord();
            for (int i = 0; i < buttons.Length; i++)
                record.Inputs.Add((milliseconds[i], buttons[i]));
            feed = new ReplayFeed(record);
            var parsed = TjaParser.Parse(chart, course, "single");
            if (parsed.Notes.Count != notes)
                throw new ArgumentException("The two chart readers disagree on the note count");
            return new PlaySession(parsed);
        }

        [Serializable]
        public sealed class Score
        {
            public int good, ok, miss, combo, best, points, rolls, balloonHits, balloons, popped, gauge;
            public bool clear;
            public double[] mistakes;

            public Score(PlaySession session)
            {
                good = session.Good;
                ok = session.Ok;
                miss = session.Bad;
                combo = session.Combo;
                best = session.MaxCombo;
                points = session.Score;
                gauge = session.GaugePercent;
                clear = session.IsClear;
                var lost = new List<double>();
                for (int i = 0; i < session.Chart.Notes.Count; i++)
                {
                    var note = session.Chart.Notes[i];
                    if (session.Missed[i]) lost.Add(note.Time);
                    if (note.IsBalloon)
                    {
                        balloons++;
                        balloonHits += session.LongHits[i];
                        if (session.LongHits[i] >= note.BalloonHits) popped++;
                    }
                }
                rolls = session.Rolls - balloonHits;
                mistakes = lost.ToArray();
            }
        }
    }
}
