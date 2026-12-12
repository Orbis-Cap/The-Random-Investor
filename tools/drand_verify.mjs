// Checks a drand beacon's BLS signature (quicknet: unchained, signatures on G1, key on G2), and that its
// randomness is SHA-256 of the signature. Anyone can run it; it needs only @noble/curves (MIT).
//   node tools/drand_verify.mjs <public_key_hex> <round> <signature_hex> <randomness_hex>
// Prints "ok" and exits 0, or prints why and exits 1.
import { bls12_381 as bls } from "@noble/curves/bls12-381";
import { createHash } from "node:crypto";

export function verifyBeacon(pk, round, sig, randomness) {
  const r = Buffer.alloc(8); r.writeBigUInt64BE(BigInt(round));
  const msg = createHash("sha256").update(r).digest();
  if (createHash("sha256").update(Buffer.from(sig, "hex")).digest("hex") !== String(randomness).toLowerCase())
    return "the randomness is not SHA-256 of the signature";
  const point = bls.shortSignatures.hash(msg);         // hash to G1 with drand's tag BLS_SIG_BLS12381G1_XMD:SHA-256_SSWU_RO_NUL_
  return bls.shortSignatures.verify(sig, point, pk) ? "" : "the signature does not match the League of Entropy's public key";
}

if (process.argv[1] && process.argv[1].endsWith("drand_verify.mjs") && process.argv.length >= 6) {
  const [pk, round, sig, rnd] = process.argv.slice(2);
  const why = verifyBeacon(pk, round, sig, rnd);
  console.log(why || "ok"); process.exit(why ? 1 : 0);
}
