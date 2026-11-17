// Built locally by Windows PowerShell using the installed .NET Framework compiler.
// No browser callback is interpreted as PowerShell or passed to a Linux shell.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Security.Principal;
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
            string directory = Path.GetDirectoryName(typeof(OmniCloudWslCallback).Assembly.Location);
            string sid = WindowsIdentity.GetCurrent().User.Value;
            return Run(args, Path.Combine(directory, "active.json"),
                "Local\\OmniCloudWslEnrollment-" + sid, Notify, Deliver,
                delegate { return (long)(DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds; });
        } catch {
            Notify("Could not deliver enrollment to WSL. Check Windows interop and rerun setup.");
            return 1;
        }
    }

    // Explicit dependencies allow tests to exercise the real lock/notification order.
    // Production always supplies the fixed session path, mutex, clock and delivery above.
    public static int Run(string[] args, string path, string mutexName,
        Action<string> notify, Func<EnrollmentAttempt, string, string> deliver, Func<long> now) {
        try {
            Uri callback;
            if (args.Length != 1 || args[0].Length > 32768 ||
                Regex.IsMatch(args[0], "[\\s\\x00-\\x1f\"<>]") ||
                !Uri.TryCreate(args[0], UriKind.Absolute, out callback) ||
                callback.Scheme != "com.cloudflare.warp" ||
                callback.Authority != "dphispace.cloudflareaccess.com" ||
                callback.AbsolutePath != "/auth" ||
                callback.Query.Length < 2 || callback.Fragment.Length != 0) {
                notify("Invalid enrollment callback. Start a fresh enrollment from setup.");
                return 1;
            }
            EnrollmentAttempt attempt = null;
            string message = null;
            bool duplicate = false;
            var serializer = new DataContractJsonSerializer(typeof(EnrollmentAttempt));
            using (var mutex = new Mutex(false, mutexName)) {
                bool held = false;
                try {
                    try { held = mutex.WaitOne(5000); }
                    catch (AbandonedMutexException) { held = true; }
                    if (!held) {
                        message = "Enrollment is busy. Retry the Open link shortly.";
                    } else if (!File.Exists(path)) {
                        message = "No active WSL enrollment. Run OmniCloud setup first.";
                    } else {
                        using (var input = File.OpenRead(path)) {
                            attempt = (EnrollmentAttempt)serializer.ReadObject(input);
                        }
                        if (attempt.deadline <= now()) {
                            message = "This enrollment attempt has expired. Start a fresh attempt from setup.";
                        } else if (attempt.consumed) {
                            duplicate = true;
                        } else {
                            attempt.consumed = true;
                            using (var output = File.Create(path)) { serializer.WriteObject(output, attempt); }
                        }
                    }
                } finally { if (held) mutex.ReleaseMutex(); }
            }
            // No UI or WSL process launch may occur inside the critical section.
            if (duplicate) { return 0; }
            if (message == null) { message = deliver(attempt, args[0]); }
            if (message != null) { notify(message); return 1; }
            return 0;
        } catch {
            // Framework exception messages may contain the secret URL.
            notify("Could not deliver enrollment to WSL. Check Windows interop and rerun setup.");
            return 1;
        }
    }

    static string Deliver(EnrollmentAttempt attempt, string callback) {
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
            process.StandardInput.WriteLine(callback);
            process.StandardInput.Close();
            if (!process.WaitForExit(45000)) {
                process.Kill();
                return "Callback delivery timed out. Start a fresh enrollment in WSL setup.";
            }
            if (process.ExitCode != 0) {
                return "WSL could not accept this callback. Check setup and start a fresh enrollment.";
            }
        }
        return null;
    }
}
