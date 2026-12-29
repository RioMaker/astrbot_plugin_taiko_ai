using System;
using System.IO;
using System.Text.Json;
using System.Runtime.Loader;
using OurTaiko;
class Check
{
    static readonly JsonSerializerOptions Json = new JsonSerializerOptions { IncludeFields = true };
    static void Main(string[] args)
    {
        foreach (var file in new []{"OurTaiko.TjaParser","OurTaiko.Core","Newtonsoft.Json"})
            AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.Combine(args[0], file + ".dll"));
        Run();
    }
    static void Run()
    {
        var job = JsonSerializer.Deserialize<TaikoReplay>(Console.ReadLine(), Json);
        var s = job.Open(out ReplayFeed feed);
        for (int i = 0; i < job.frames; i++) {
            double t = job.TimeAt(i);
            while (feed.TryTake(t, out double at, out bool ka, out _)) s.Hit(ka, at);
            s.Advance(t, false);
        }
        Console.WriteLine(JsonSerializer.Serialize(new TaikoReplay.Score(s),Json));
    }
}
