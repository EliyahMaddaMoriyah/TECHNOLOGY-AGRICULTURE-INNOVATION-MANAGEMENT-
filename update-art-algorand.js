// Usage: node update-art-algorand.js <assetId> <batch> <hash> <metaUrl> <imageUrl>
// Adds the artwork link to an existing Algorand passport by sending an asset-config transaction with a new ARC-69 note.
// Only the manager account (this server's account) can do this. The manager is kept as it is; the other addresses stay empty.
const algosdk = require("algosdk");
function need(n) { const v = process.env[n]; if (!v) { console.error("Missing environment variable " + n); process.exit(2); } return v; }
(async () => {
  const [asset, batch, hash, metaUrl, imageUrl] = process.argv.slice(2);
  if (!/^\d+$/.test(asset || "") || !/^TAIM-B-\d{4,}$/.test(batch || "") || !/^[0-9a-f]{64}$/.test(hash || "") || !/^https?:\/\//.test(metaUrl || "") || !/^https?:\/\//.test(imageUrl || "")) { console.error("Bad arguments"); process.exit(2); }
  const net = process.env.ALGORAND_NETWORK || "testnet";
  const algod = new algosdk.Algodv2("", process.env.ALGORAND_NODE_URL || ("https://" + net + "-api.algonode.cloud"), "");
  const acct = algosdk.mnemonicToSecretKey(need("ALGORAND_MNEMONIC"));
  const params = await algod.getTransactionParams().do();
  const note = new TextEncoder().encode(JSON.stringify({ standard: "arc69", description: "TAIM batch passport", external_url: metaUrl, media_url: imageUrl, mime_type: "image/png", properties: { batch: batch, ledger_hash: hash } }));
  const txn = algosdk.makeAssetConfigTxnWithSuggestedParamsFromObject({ from: acct.addr, assetIndex: Number(asset), manager: acct.addr, note: note, suggestedParams: params, strictEmptyAddressChecking: false });
  const sent = await algod.sendRawTransaction(txn.signTxn(acct.sk)).do();
  await algosdk.waitForConfirmation(algod, sent.txId, 6);
  console.log(JSON.stringify({ tx: sent.txId, net }));
  process.exit(0);
})().catch(e => { console.error(e.message); process.exit(1); });
