import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { test } from "node:test";
import { previewLocalApk } from "../assets/browser-local-apk.mjs";

function archive(names) {
  return execFileSync("python3", ["-c", `
import io, sys, warnings, zipfile
output = io.BytesIO()
warnings.filterwarnings('ignore', category=UserWarning)
with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as z:
    for name in sys.argv[1:]:
        z.writestr(name, b'fixture')
    z.comment = b'optional archive comment'
sys.stdout.buffer.write(output.getvalue())
`, ...names]);
}

const bytes = archive(["assets/readme.txt", "AndroidManifest.xml", "classes.dex"]);

function tablet() {
  return {
    canWrite: true, writes: [],
    async assertIdentity() {},
    async install(data) { this.writes.push(data); },
  };
}

test("reviews any local standalone APK and installs exactly the reviewed bytes on confirmation", async () => {
  const target = tablet();
  const file = new File([bytes], "My app's experimental build.APK", {type: "application/octet-stream"});
  const plan = await previewLocalApk(target, file);
  assert.deepEqual(target.writes, []);
  assert.ok(plan.details.some(item => item.includes(file.name)));
  assert.ok(plan.details.some(item => item.includes(createHash("sha256").update(bytes).digest("hex"))));
  assert.ok(plan.details.some(item => item.includes(String(bytes.length))));
  assert.match(plan.warnings.join(" "), /publisher/i);
  assert.match(plan.warnings.join(" "), /update|replace/i);

  // Switching or losing the original file after review cannot substitute its bytes.
  file.arrayBuffer = () => { throw new Error("The source changed"); };
  assert.match(await plan.apply(), /Android reported a successful install/i);
  assert.equal(target.writes.length, 1);
  assert.deepEqual(Buffer.from(target.writes[0]), bytes);
});

test("rejects an empty file, an APK set, a ZIP masquerading as an APK and broken directories", async () => {
  const invalid = [
    null, new File([], "empty.apk"), new File([bytes], "Split.apks"),
    new File(["plain text"], "fake.apk"),
    new File([archive(["assets/AndroidManifest.xml"])], "nested.apk"),
    new File([archive(["AndroidManifest.xml", "AndroidManifest.xml"])], "duplicate.apk"),
    new File([bytes.subarray(0, bytes.length - 2)], "incomplete.apk"),
  ];
  const target = tablet();
  for (const file of invalid) await assert.rejects(previewLocalApk(target, file), /apk|manifest|archive/i);
  assert.deepEqual(target.writes, []);
});

test("rejects an oversized APK before loading its contents", async () => {
  const file = new File(["fixture"], "large.apk");
  Object.defineProperty(file, "size", {value: 256 * 1024 * 1024 + 1});
  file.arrayBuffer = () => assert.fail("oversized file was read");
  await assert.rejects(previewLocalApk(tablet(), file), /256 MiB/);
});

test("read-only sessions cannot preview an install and a disconnected session fails review", async () => {
  const file = new File([bytes], "F-Droid.apk");
  const target = tablet();
  target.canWrite = false;
  target.writeLimit = "Switch to the primary adult profile, then reconnect.";
  await assert.rejects(previewLocalApk(target, file), /adult profile/i);
  target.canWrite = true;
  target.assertIdentity = async () => { throw new Error("USB disconnected"); };
  await assert.rejects(previewLocalApk(target, file), /disconnected/i);
  assert.deepEqual(target.writes, []);
});

test("a refused installation keeps Android's error and never reports success", async () => {
  const target = tablet();
  const plan = await previewLocalApk(target, new File([bytes], "F-Droid.apk"));
  target.install = async () => { throw new Error("INSTALL_FAILED_UPDATE_INCOMPATIBLE"); };
  const messages = [];
  await assert.rejects(plan.apply(message => messages.push(message)), /INSTALL_FAILED_UPDATE_INCOMPATIBLE/);
  assert.ok(messages.every(message => !/success/i.test(message)));
});
