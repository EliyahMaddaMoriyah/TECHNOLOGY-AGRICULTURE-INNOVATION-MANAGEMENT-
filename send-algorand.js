// Usage: node send-algorand.js <assetId> <receiverAddress>  -> prints JSON {tx, state, net}
// The receiver must already have opted in to the asset.
const algosdk = require("algosdk");
function need(n) { const v = process.env[n]; if (!v) { console.error("Missing environment variable " + n); process.exit(2); } return v; }
(async () => {
  const [asset, to] = process.argv.slice(2);
  if (!/^\d+$/.test(asset || "") || !/^[A-Z2-7]{58}$/.test(to || "")) { console.error("Bad arguments"); process.exit(2); }
  const net = process.env.ALGORAND_NETWORK || "testnet";
  const algod = new algosdk.Algodv2("", process.env.ALGORAND_NODE_URL || ("https://" + net + "-api.algonode.cloud"), "");
  const acct = algosdk.mnemonicToSecretKey(need("ALGORAND_MNEMONIC"));
  const params = await algod.getTransactionParams().do();
  const txn = algosdk.makeAssetTransferTxnWithSuggestedParamsFromObject({ from: acct.addr, to: to, amount: 1, assetIndex: Number(asset), suggestedParams: params });
  const sent = await algod.sendRawTransaction(txn.signTxn(acct.sk)).do();
  await algosdk.waitForConfirmation(algod, sent.txId, 6);
  console.log(JSON.stringify({ tx: sent.txId, state: "sent", net }));
  process.exit(0);
})().catch(e => { console.error(e.message); process.exit(1); });
