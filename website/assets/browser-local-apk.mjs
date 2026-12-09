// Match the byte limit enforced by the browser USB transport.
const maxApkBytes = 256 * 1024 * 1024;
const manifestName = new TextEncoder().encode("AndroidManifest.xml");

function hasApkManifest(bytes) {
  // Check the ZIP directory without inflating untrusted entries. Android parses
  // the manifest and validates APK signatures and compatibility during install.
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const last = bytes.length - 22; // Minimum ZIP end-of-central-directory record.
  const first = Math.max(0, last - 65535); // Maximum ZIP comment length.
  let end = last;
  while (end >= first) {
    if (view.getUint32(end, true) === 0x06054b50 && view.getUint16(end + 20, true) === last - end) break;
    end--;
  }
  if (end < first) return false;
  let offset = view.getUint32(end + 16, true);
  const count = view.getUint16(end + 10, true);
  if (view.getUint32(end + 4, true) !== 0 || view.getUint16(end + 8, true) !== count ||
      offset + view.getUint32(end + 12, true) !== end) return false;
  let manifests = 0;
  for (let i = 0; i < count; i++) {
    if (offset + 46 > end || view.getUint32(offset, true) !== 0x02014b50) return false;
    const nameSize = view.getUint16(offset + 28, true);
    const next = offset + 46 + nameSize + view.getUint16(offset + 30, true) + view.getUint16(offset + 32, true);
    if (next > end) return false;
    if (nameSize === manifestName.length && manifestName.every((byte, index) => bytes[offset + 46 + index] === byte)) {
      if (view.getUint32(offset + 24, true) === 0) return false;
      manifests++;
    }
    offset = next;
  }
  return offset === end && manifests === 1;
}

export async function previewLocalApk(session, file) {
  if (!session?.canWrite) throw new Error(session?.writeLimit || "Connect a writable Fire tablet first.");
  if (!(file instanceof File) || !file.name.toLowerCase().endsWith(".apk")) {
    throw new Error("Choose one standalone .apk file. Split APK sets need their complete set and a compatible installer.");
  }
  if (file.size === 0 || file.size > maxApkBytes) throw new Error("Choose a nonempty APK of at most 256 MiB.");
  // A single private snapshot binds the displayed hash to the USB transfer
  // even if the original file on disk changes while the preview is open.
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (bytes.length !== file.size) throw new Error("The selected APK changed while reading. Choose the file again.");
  if (!hasApkManifest(bytes)) throw new Error("Choose a standalone APK with an AndroidManifest.xml at its root.");
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  const sha256 = Array.from(digest, byte => byte.toString(16).padStart(2, "0")).join("");
  await session.assertIdentity();
  const name = file.name.replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu, c => "\\u{" + c.codePointAt(0).toString(16) + "}");
  return {
    title: "Install a local APK",
    details: [name + " (" + bytes.length + " bytes)", "SHA-256 " + sha256],
    warnings: [
      "Compare this file’s SHA-256 with the publisher’s checksum. This installer does not verify the publisher or scan for malware.",
      "This can update an installed app. Android checks that the APK’s signing key is valid for the update.",
    ],
    async apply(report = () => {}) {
      report("Installing " + name + " for the primary profile…");
      // The bound session rechecks the tablet identity and requires its write lock.
      // install() only resolves when Android's package manager returns Success.
      await session.install(bytes);
      return "Android reported a successful install for " + name + ".";
    },
  };
}
