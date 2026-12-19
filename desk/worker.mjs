// The Python runtime and time-zone data load before the UI accepts input.
import { loadPyodide } from "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs";

async function boot() {
  const [runtime, response] = await Promise.all([
    loadPyodide({
      indexURL: "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/",
      packages: ["tzdata"],
      stdout: () => {}, stderr: () => {},
    }),
    fetch("./engine.json", {credentials: "omit", cache: "no-cache"}),
  ]);
  if (!response.ok) throw new Error("Sources unavailable");
  const source = await response.json();
  runtime.FS.mkdir("vox");
  for (const name of ["__init__", "language", "store", "catalog", "engine"]) {
    runtime.FS.writeFile("vox/" + name + ".py", source[name]);
  }
  runtime.FS.writeFile("runner.py", source.runner);
  const dispatch = runtime.runPython("from runner import connect\nconnect()");
  self.onmessage = ({data: {id, path, body}}) => {
    try {
      const result = JSON.parse(dispatch(JSON.stringify([path, body ?? null])));
      self.postMessage({id, result});
    } catch {
      self.postMessage({id, error: true});
    }
  };
  self.postMessage({ready: true});
}
boot().catch(() => self.postMessage({failed: true}));
