// Built locally by Windows PowerShell using the installed .NET Framework compiler.
// No browser callback is interpreted as PowerShell or passed to a Linux shell.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

[DataContract]
public class EnrollmentAttempt {
    [DataMember] public string id;
    [DataMember] public string arguments;
    [DataMember] public long deadline;
    [DataMember] public bool consumed;
}

public static class OmniCloudWslCallback {
    static void Notify(string message) {
        MessageBox.Show(message, "OmniCloud WSL enrollment", MessageBoxButtons.OK, MessageBoxIcon.Information);
    }
    [STAThread]
    public static int Main(string[] args) {
        try {
            Uri callback;
            if (args.Length != 1 || args[0].Length > 32768 ||
                Regex.IsMatch(args[0], "[\\s\\x00-\\x1f\"<>]") ||
                !Uri.TryCreate(args[0], UriKind.Absolute, out callback) ||
                callback.Scheme != "com.cloudflare.warp" ||
                callback.Authority != "dphispace.cloudflareaccess.com" ||
                callback.AbsolutePath != "/auth" ||
                callback.Query.Length < 2 || callback.Fragment.Length != 0) {
                Notify("Invalid enrollment callback. Start a fresh enrollment from setup.");
                return 1;
            }
            string directory = Path.GetDirectoryName(typeof(OmniCloudWslCallback).Assembly.Location);
            string path = Path.Combine(directory, "active.json");
            string sid = WindowsIdentity.GetCurrent().User.Value;
            EnrollmentAttempt attempt;
            var serializer = new DataContractJsonSerializer(typeof(EnrollmentAttempt));
            using (var mutex = new Mutex(false, "Local\\OmniCloudWslEnrollment-" + sid)) {
                bool held = false;
                try {
                    try { held = mutex.WaitOne(5000); }
                    catch (AbandonedMutexException) { held = true; }
                    if (!held) { Notify("Enrollment is busy. Retry the Open link shortly."); return 1; }
                    if (!File.Exists(path)) { Notify("No active WSL enrollment. Run OmniCloud setup first."); return 1; }
                    using (var input = File.OpenRead(path)) {
                        attempt = (EnrollmentAttempt)serializer.ReadObject(input);
                    }
                    long now = (long)(DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds;
                    if (attempt.deadline <= now || attempt.consumed) {
                        Notify("This enrollment attempt has ended or already received a callback. Check setup or start a fresh attempt.");
                        return 1;
                    }
                    attempt.consumed = true;
                    using (var output = File.Create(path)) { serializer.WriteObject(output, attempt); }
                } finally { if (held) mutex.ReleaseMutex(); }
            }
            var start = new ProcessStartInfo();
            start.FileName = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "System32", "wsl.exe");
            start.Arguments = attempt.arguments;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.RedirectStandardInput = true;
            start.RedirectStandardOutput = true;
            start.RedirectStandardError = true;
            using (var process = Process.Start(start)) {
                // Drain both pipes concurrently; never display callback/CLI output.
                process.OutputDataReceived += delegate { };
                process.ErrorDataReceived += delegate { };
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                process.StandardInput.WriteLine(args[0]);
                process.StandardInput.Close();
                if (!process.WaitForExit(45000)) {
                    process.Kill();
                    Notify("Callback delivery timed out. Start a fresh enrollment in WSL setup.");
                    return 1;
                }
                if (process.ExitCode != 0) {
                    Notify("WSL could not accept this callback. Check setup and start a fresh enrollment.");
                    return 1;
                }
            }
            return 0;
        } catch {
            // Framework exception messages may contain the secret URL.
            Notify("Could not deliver enrollment to WSL. Check Windows interop and rerun setup.");
            return 1;
        }
    }
}
