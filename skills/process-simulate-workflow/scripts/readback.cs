// Body passed to TxTools' run_csharp. Only use a fresh offline disposable .psz copy.
var proc = System.Diagnostics.Process.GetCurrentProcess();
var file = System.Text.Encoding.UTF8.GetString(Convert.FromBase64String("__STUDY__"));
var root = System.Text.Encoding.UTF8.GetString(Convert.FromBase64String("__OUT__"));
var argsPS = System.Environment.GetCommandLineArgs();
if (proc.Id != __PID__ || !argsPS.Any(x => string.Equals(x,"offline",StringComparison.OrdinalIgnoreCase)) ||
    !argsPS.Any(x =>
        string.Equals(x, file, StringComparison.OrdinalIgnoreCase)) ||
    proc.MainWindowTitle.IndexOf("[" + System.IO.Path.GetFileName(file) + "]",
        StringComparison.OrdinalIgnoreCase) < 0) return "GUARD: PID / offline / file / window title";
var doc = TxApplication.ActiveDocument;
if (doc == null || doc.CurrentStudy == null) return "GUARD: no active study";
var player = doc.SimulationPlayer;
if (player.IsSimulationRunning()) return "GUARD: simulation running";
var inv = System.Globalization.CultureInfo.InvariantCulture;
Func<double,string> fmt = n => n.ToString("R", inv);
Func<string,string> csv = x => "\"" + (x ?? "").Replace("\"","\"\"") + "\"";
Func<TxTransformation,string> pose = x => {
    var p = x.Translation;
    var u = x.TransformNormal(new TxVector(1,0,0));
    var v = x.TransformNormal(new TxVector(0,1,0));
    return string.Join(",", new double[]{p.X,p.Y,p.Z,u.X,u.Y,u.Z,v.X,v.Y,v.Z}.Select(fmt).ToArray());
};
if (__SIGNALS__) {
    var plc = doc.PlcProgramRoot.CurrentPlcProgram;
    if (plc == null) return "GUARD: missing PLC program";
    using (var f = new System.IO.StreamWriter(System.IO.Path.Combine(root,"ps.csv"),false,System.Text.Encoding.UTF8)){
        f.WriteLine("name,type,address,active,kind");
        foreach (TxPlcSignalBase s in plc.GetSignals(new TxTypeFilter(typeof(ITxPlcSignal))))
            f.WriteLine(csv(s.Name)+","+s.DataType+","+csv(s.IECFormatAddress)+","+s.Active+","+s.GetType().Name);
    }
}
if (__MOTION__) {
    var opname = System.IO.File.ReadAllText(System.IO.Path.Combine(root,"op.txt"));
    var hits = doc.GetObjectsByName(opname);
    if (hits.Count != 1 || !(hits[0] is TxCompoundOperation)) return "GUARD: operation ambiguous or missing";
    var op = (TxCompoundOperation)hits[0];
    var lines = System.IO.File.ReadAllLines(System.IO.Path.Combine(root,"times.txt"));
    if (Math.Abs(op.Duration - double.Parse(lines.Last(),inv)) > 0.0001)
        return "GUARD: duration mismatch " + fmt(op.Duration);
    var names = System.IO.File.ReadAllLines(System.IO.Path.Combine(root,"names.txt"));
    var pairs = System.IO.File.ReadAllLines(System.IO.Path.Combine(root,"pairs.txt")).Select(s=>s.Split('\t')).ToArray();
    var lookup = new System.Collections.Generic.Dictionary<string,ITxLocatableObject>();
    foreach (string name in names.Concat(pairs.SelectMany(z=>z)).Distinct()) {
        var found=doc.GetObjectsByName(name).Cast<object>().OfType<ITxLocatableObject>().ToList();
        if (found.Count != 1) return "GUARD: object ambiguous or missing " + name;
        lookup.Add(name,found[0]);
    }
    var savedOp = doc.CurrentOperation;
    double savedTime = savedOp==null ? 0.0 : player.CurrentTime;
    if (savedTime > 0.00001) return "GUARD: rewind the test copy first";
    try {
        doc.CurrentOperation=op;
        player.Rewind();
        using (var pos = new System.IO.StreamWriter(System.IO.Path.Combine(root,"poses.csv"),false,System.Text.Encoding.UTF8))
        using (var gap = new System.IO.StreamWriter(System.IO.Path.Combine(root,"gaps.csv"),false,System.Text.Encoding.UTF8)) {
            pos.WriteLine("__POSE__");
            gap.WriteLine("time_s,a,b,mm");
            foreach (string at in lines) {
                double tm=double.Parse(at,inv);
                player.JumpSimulationToTime(tm,false,TxSimulationPlayerSource.CurrentPlayer);
                if (Math.Abs(player.CurrentTime-tm)>0.0001) return "GUARD: time mismatch "+at+" / "+fmt(player.CurrentTime);
                foreach (string name in names) {
                    var body=lookup[name];
                    var owner=body.AttachmentParent;
                    var world=body.AbsoluteLocation;
                    var rel=owner==null ? world : owner.AbsoluteLocation.Inverse*world;
                    pos.WriteLine(at+","+csv(name)+","+csv(owner==null?"":owner.Name)+","+pose(world)+","+pose(rel));
                }
                foreach (var pair in pairs) {
                    double dist;TxVector p1,p2;
                    lookup[pair[0]].GetMinimalDistance(lookup[pair[1]],out dist,out p1,out p2);
                    gap.WriteLine(at+","+csv(pair[0])+","+csv(pair[1])+","+fmt(dist));
                }
            }
        }
    } finally {
        player.Rewind();
        doc.CurrentOperation=savedOp;
    }
}
return "READBACK_OK_" + proc.Id;
