// Usage: node mint-tron.js TAIM-B-0001 <64-char ledger hash>  -> prints JSON {token, serial, tx, net}
// Calls mint() on your deployed TaimPassport TRC-721 contract. The token id IS the ledger hash (as a number).
const mod = require("tronweb");
const TronWeb = mod.TronWeb || mod;
function need(n) { const v = process.env[n]; if (!v) { console.error("Missing environment variable " + n); process.exit(2); } return v; }
(async () => {
  const [batch, hash, metaUrl] = process.argv.slice(2);
  if (!/^TAIM-B-\d{4,}$/.test(batch || "") || !/^[0-9a-f]{64}$/.test(hash || "")) { console.error("Bad arguments"); process.exit(2); }
  const net = process.env.TRON_NETWORK || "nile";   // nile = test network
  const host = process.env.TRON_FULL_NODE || (net === "mainnet" ? "https://api.trongrid.io" : "https://nile.trongrid.io");
  const key = need("TRON_PRIVATE_KEY");
  const tw = new TronWeb({ fullHost: host, privateKey: key });
  if (process.env.TRON_PRO_API_KEY) tw.setHeader({ "TRON-PRO-API-KEY": process.env.TRON_PRO_API_KEY });
  const contract = await tw.contract().at(need("TRON_CONTRACT"));
  const tokenId = BigInt("0x" + hash).toString();
  const txid = await contract.mint(tw.address.fromPrivateKey(key), tokenId, metaUrl || ("taim:" + batch)).send({ feeLimit: 200000000, shouldPollResponse: false });
  for (let i = 0; i < 30; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const info = await tw.trx.getTransactionInfo(txid);
    if (info && info.id) {
      if (info.receipt && info.receipt.result && info.receipt.result !== "SUCCESS") throw new Error("Contract call failed: " + info.receipt.result);
      console.log(JSON.stringify({ token: tokenId, serial: null, tx: txid, net: net === "mainnet" ? "mainnet" : "nile" }));
      process.exit(0);
    }
  }
  throw new Error("No confirmation after 60 seconds. Check TronScan for transaction " + txid + " before retrying.");
})().catch(e => { console.error(e.message || String(e)); process.exit(1); });
