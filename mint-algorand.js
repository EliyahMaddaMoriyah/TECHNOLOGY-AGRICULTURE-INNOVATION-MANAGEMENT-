// Usage: node mint-algorand.js TAIM-B-0001 <64-char ledger hash>  -> prints JSON {token, serial, tx, net}
// Creates one Algorand Standard Asset with total supply 1 (an NFT) using the ARC-69 note format.
const algosdk = require("algosdk");
function need(n) { const v = process.env[n]; if (!v) { console.error("Missing environment variable " + n); process.exit(2); } return v; }
(async () => {
  const [batch, hash, metaUrl, imageUrl] = process.argv.slice(2);
  if (!/^TAIM-B-\d{4,}$/.test(batch || "") || !/^[0-9a-f]{64}$/.test(hash || "")) { console.error("Bad arguments"); process.exit(2); }
  const net = process.env.ALGORAND_NETWORK || "testnet";
  const url = process.env.ALGORAND_NODE_URL || ("https://" + net + "-api.algonode.cloud");
  const algod = new algosdk.Algodv2("", url, "");
  const acct = algosdk.mnemonicToSecretKey(need("ALGORAND_MNEMONIC"));   // 25 words: keep on the server only
  const params = await algod.getTransactionParams().do();
  const note = new TextEncoder().encode(JSON.stringify({
    standard: "arc69", description: "TAIM batch passport", external_url: metaUrl, media_url: imageUrl, mime_type: "image/png", properties: { batch: batch, ledger_hash: hash } }));
  const txn = algosdk.makeAssetCreateTxnWithSuggestedParamsFromObject({
    from: acct.addr, total: 1, decimals: 0, defaultFrozen: false,
    unitName: "TAIMP", assetName: "TAIM " + batch, manager: acct.addr, note: note, suggestedParams: params });
  const sent = await algod.sendRawTransaction(txn.signTxn(acct.sk)).do();
  const confirmed = await algosdk.waitForConfirmation(algod, sent.txId, 6);
  console.log(JSON.stringify({ token: String(confirmed["asset-index"]), serial: null, tx: sent.txId, net: net }));
  process.exit(0);
})().catch(e => { console.error(e.message); process.exit(1); });
