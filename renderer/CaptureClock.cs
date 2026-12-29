// Built inside OurTaiko.Runtime so the existing scene clock remains the source
// of time for the hit flashes, the HUD and the note arcs.
namespace OurTaiko
{
    internal static class CaptureClock
    {
        internal static SongClock Of(PlayScene scene) => scene.Clock;
    }
}
