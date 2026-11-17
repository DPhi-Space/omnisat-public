// Compiled with the production launcher into a test library by Windows PowerShell.
// Uses an isolated session file and mutex; never touches the installed bridge.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.Serialization.Json;
using System.Text;

public static class CallbackRegression {
    static void Check(bool condition, string message) {
        if (!condition) { throw new Exception(message); }
    }
    static void WriteAttempt(string path, long deadline, bool consumed) {
        var value = new EnrollmentAttempt { id="test", arguments="unused", deadline=deadline, consumed=consumed };
        using (var output = File.Create(path)) {
            new DataContractJsonSerializer(typeof(EnrollmentAttempt)).WriteObject(output, value);
        }
    }
    static void CheckLockFromOtherProcess(string name) {
        // A same-thread probe would be recursive and would miss the original bug.
        string script = "$m = New-Object Threading.Mutex($false, '" + name + "'); " +
            "try { if ($m.WaitOne(1000)) { $m.ReleaseMutex(); exit 0 }; exit 1 } finally { $m.Dispose() }";
        var start = new ProcessStartInfo();
        start.FileName = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),
            "System32", "WindowsPowerShell", "v1.0", "powershell.exe");
        start.Arguments = "-NoProfile -NonInteractive -EncodedCommand " +
            Convert.ToBase64String(Encoding.Unicode.GetBytes(script));
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        using (var child = Process.Start(start)) {
            if (!child.WaitForExit(15000)) { child.Kill(); throw new Exception("Lock probe timed out"); }
            Check(child.ExitCode == 0, "Another process could not acquire the mutex while notification was active");
        }
    }
    public static void Run(string directory) {
        string path = Path.Combine(directory, "active.json");
        string mutexName = "Local\\OmniCloudBridgeRegression-" + Guid.NewGuid().ToString("N");
        string[] callback = { "com.cloudflare.warp://dphispace.cloudflareaccess.com/auth?token=fixture" };
        int deliveries = 0;
        var notifications = new List<string>();
        Action<string> notify = delegate(string message) {
            notifications.Add(message);
            // Notification is deliberately kept active until the child finishes.
            CheckLockFromOtherProcess(mutexName);
        };
        Func<EnrollmentAttempt, string, string> deliver = delegate(EnrollmentAttempt attempt, string value) {
            deliveries++;
            CheckLockFromOtherProcess(mutexName);
            return null;
        };
        Func<long> now = delegate { return 100; };

        WriteAttempt(path, 1000, false);
        Check(OmniCloudWslCallback.Run(callback, path, mutexName, notify, deliver, now) == 0, "First callback failed");
        Check(OmniCloudWslCallback.Run(callback, path, mutexName, notify, deliver, now) == 0, "Duplicate was not a quiet success");
        Check(deliveries == 1 && notifications.Count == 0, "Duplicate submitted twice or displayed a notification");

        WriteAttempt(path, 0, true);
        Check(OmniCloudWslCallback.Run(callback, path, mutexName, notify, deliver, now) == 1, "Expired attempt was accepted");
        Check(notifications.Count == 1 && notifications[0].Contains("expired"), "Expired attempt did not give actionable feedback");
        File.Delete(path);
        Check(OmniCloudWslCallback.Run(callback, path, mutexName, notify, deliver, now) == 1, "Missing attempt was accepted");
        Check(notifications.Count == 2 && notifications[1].Contains("No active"), "Missing attempt did not give feedback");

        WriteAttempt(path, 1000, false);
        Func<EnrollmentAttempt, string, string> rejected = delegate { return "Delivery failed"; };
        Check(OmniCloudWslCallback.Run(callback, path, mutexName, notify, rejected, now) == 1, "Delivery failure was lost");
        Check(notifications.Count == 3 && notifications[2] == "Delivery failed", "Delivery failure notification missing");
        Check(OmniCloudWslCallback.Run(callback, path, mutexName, notify, deliver, now) == 0, "Consumed attempt was resubmitted after delivery failure");
        Check(deliveries == 1 && notifications.Count == 3, "Delivery failure reset consumption");

        // Exceptions after lock acquisition must also release it and hide details.
        File.WriteAllText(path, "not valid json: fixture-secret");
        Check(OmniCloudWslCallback.Run(callback, path, mutexName, notify, deliver, now) == 1, "Malformed metadata was accepted");
        Check(notifications.Count == 4 && !notifications[3].Contains("fixture-secret"), "Raw exception details leaked");
    }
}
