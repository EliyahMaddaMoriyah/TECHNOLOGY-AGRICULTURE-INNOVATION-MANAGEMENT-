// Usage: node send-tron.js <tokenId> <ignored> <receiverAddress>  -> prints JSON {tx, state, net}
// Calls adminTransfer() on TaimPassport.sol (v13 contract). Only the issuer can move a passport; holders cannot resell it.
const mod = require("tronweb");
const TronWeb = mod.TronWeb || mod;
function need(n) { const v = process.env[n]; if (!v) { console.error("Missing environment variable " + n); process.exit(2); } return v; }
(async () => {
  const [tokenId, , to] = process.argv.slice(2);
  if (!/^\d+$/.test(tokenId || "") || !/^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(to || "")) { console.error("Bad arguments"); process.exit(2); }
  const net = process.env.TRON_NETWORK || "nile";
  const tw = new TronWeb({ fullHost: process.env.TRON_FULL_NODE || (net === "mainnet" ? "https://api.trongrid.io" : "https://nile.trongrid.io"), privateKey: need("TRON_PRIVATE_KEY") });
  if (process.env.TRON_PRO_API_KEY) tw.setHeader({ "TRON-PRO-API-KEY": process.env.TRON_PRO_API_KEY });
  const contract = await tw.contract().at(need("TRON_CONTRACT"));
  const txid = await contract.adminTransfer(to, tokenId).send({ feeLimit: 200000000, shouldPollResponse: false });
  for (let i = 0; i < 30; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const info = await tw.trx.getTransactionInfo(txid);
    if (info && info.id) {
      if (info.receipt && info.receipt.result && info.receipt.result !== "SUCCESS") throw new Error("Contract call failed: " + info.receipt.result);
      console.log(JSON.stringify({ tx: txid, state: "sent", net: net === "mainnet" ? "mainnet" : "nile" })); process.exit(0);
    }
  }
  throw new Error("No confirmation after 60 seconds. Check TronScan for transaction " + txid);
})().catch(e => { console.error(e.message || String(e)); process.exit(1); });
