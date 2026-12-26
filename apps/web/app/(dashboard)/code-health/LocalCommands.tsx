import { useState } from "react";
import { Check, Copy, Terminal } from "lucide-react";

// PowerShell interprets smart quotes as delimiters. Avoid those, control
// characters and ambiguous native argument quoting in pasted commands.
function relativePath(path: string) {
  return path.length > 0 && !path.startsWith("-") && !/[^\x20-\x7e]|[":\\]/.test(path)
    && path.split("/").every((part) => part && part !== "." && part !== "..");
}

function quoted(value: string) {
  return "'" + value.replaceAll("'", "''") + "'";
}

function Command({ value }: { value: string }) {
  const [copied, setCopied] = useState("");
  const [failed, setFailed] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(value);
      setFailed(false);
    } catch {
      setFailed(true);
      setCopied("");
    }
  }
  return (
    <div className="space-y-2">
      <div className="iq-row rounded-lg border border-[#253448] bg-[#0b111b] p-3">
        <code className="flex-[1_1_300px] select-all text-xs leading-5 text-[#a1eddc] [overflow-wrap:anywhere]">{value}</code>
        <button className="iq-button" onClick={copy} type="button" aria-live="polite">
          {copied === value ? <><Check size={14} /> Copied</> : <><Copy size={14} /> Copy command</>}
        </button>
      </div>
      {failed && <p role="alert">Select the command above and copy it manually.</p>}
    </div>
  );
}

export function ScanCommand({ project, first }: { project: string; first: boolean }) {
  const [watch, setWatch] = useState(false);
  if (!/^[0-9a-f-]{36}$/i.test(project)) return null;
  return (
    <details className="iq-panel space-y-4 p-5 text-sm" open={first}>
      <summary className="cursor-pointer font-semibold">
        <Terminal size={16} className="mr-2 inline" />
        {first ? "Scan your first repository" : "Run a new scan"}
      </summary>
      <p>Open PowerShell in IncidentIQ’s <code>apps/api</code> folder and activate its Python environment. This command scans IncidentIQ. To scan another trusted Git repository, replace <code>../..</code> with its path.</p>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={watch} onChange={(event) => setWatch(event.target.checked)} />
        Check for changes every minute until I stop the command
      </label>
      <Command value={"python -m app.domains.code_health.scan --repo ../.. --project " + quoted(project) + (watch ? " --watch" : "")} />
      <p className="iq-muted">Optional inputs include <code>--labels fixes.csv</code> for confirmed commit and path pairs, <code>--coverage coverage.json</code> and <code>--junit results.xml</code>. Use paths relative to the repository root inside each report.</p>
      <p className="iq-muted">Sign in when prompted. The scanner sends paths, counts, rule locations and revision details to your local IncidentIQ project. Source text stays in the checkout. Refresh this page to see the result.</p>
    </details>
  );
}

export function supportsLocalPreview(rule: string) {
  return ["mutable_default", "blocking_sleep", "tuple_assert", "literal_identity"].includes(rule);
}

export function LocalPreview({ path, rule, line }: { path: string; rule: string; line: number }) {
  const [tests, setTests] = useState("");
  const [runner, setRunner] = useState("unittest");
  if (!path.toLowerCase().endsWith(".py") || !supportsLocalPreview(rule)
    || !Number.isSafeInteger(line) || line < 1) return null;
  if (!relativePath(path)) return <p className="iq-muted">Review this path manually. It cannot be safely copied into a PowerShell command.</p>;
  const directory = tests.trim().replaceAll("\\", "/");
  return (
    <details className="mt-3 space-y-3">
      <summary className="cursor-pointer font-medium text-[#42dfc1]">Preview a local fix</summary>
      {rule === "tuple_assert" && <p>Only a single-line pair with a literal message is eligible. Verify that invalid input should raise an assertion.</p>}
      {rule === "literal_identity" && <p>Only simple comparisons between a variable and a literal are eligible. Confirm that the intent is value equality.</p>}
      <p>Run from <code>apps/api</code> in PowerShell. The tool checks the proposed change and runs local tests. Only run tests from a repository you trust.</p>
      <label className="grid gap-1.5">
        Test folder, relative to the repository root
        <input placeholder="e.g. tests/unit" className="w-full sm:max-w-xs" value={tests} onChange={(event) => setTests(event.target.value)} />
      </label>
      <label className="flex items-center gap-3">Test runner
        <select value={runner} onChange={(e) => setRunner(e.target.value)}>
          <option value="unittest">unittest</option><option value="pytest">pytest</option>
        </select>
      </label>
      {relativePath(directory)
        ? <Command value={"python -m app.domains.code_health.repair --repo ../.. --path " + quoted(path) + " --rule " + rule + " --line " + line + " --tests " + quoted(directory) + " --runner " + runner} />
        : directory && <p role="alert">Use a relative folder name with plain characters, such as tests/unit.</p>}
      <p className="iq-muted">Use the same repository as your scan. Replace <code>../..</code> if necessary. Review the preview and test results before adding <code>--apply --expect &lt;preview_id&gt;</code> with the returned ID. Keep the receipt to undo with <code>--rollback &lt;receipt&gt;</code>.</p>
    </details>
  );
}
