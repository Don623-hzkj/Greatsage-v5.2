// Run with Node.js from the source package. Read the same response tables as the UI.
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const read = file => fs.readFileSync(path.join(__dirname, file), "utf8");
const html = read("results/Greatsage.html");
const marker = "const bundle=";
const start = html.indexOf(marker) + marker.length;
const data = JSON.parse(html.slice(start, html.indexOf(";\n", start)));
const model = vm.runInThisContext(read("engine.js") + "\nmakeModel")(data.lib);
const used = model.channel.map(c => !c.hold);
const settings = {ip:607.5, n0:4.2, power:1.25, gain:1.08, offset:.32, noise:1};
const samples = [];
for (let i = 0; i < 100; i++) {
  const seed = (42 + 0x9e3779b9 * i) >>> 0;
  const obs = model.generate({...settings, seed});
  samples.push([false, true].map(cal => model.infer(obs, used, cal)));
}
for (const calibration of [0, 1]) {
  for (const key of ["ip", "n0", "power"]) {
    const v = settings[key];
    const estimates = samples.map(pair => pair[calibration][key]);
    const rmse = Math.sqrt(estimates.reduce((sum, fit) => sum + (fit.mean-v)**2, 0) / samples.length);
    const hits = estimates.filter(fit => fit.lo <= v && v <= fit.hi).length;
    console.log({calibration: Boolean(calibration), key, rmse, hits, trials:samples.length});
  }
}
