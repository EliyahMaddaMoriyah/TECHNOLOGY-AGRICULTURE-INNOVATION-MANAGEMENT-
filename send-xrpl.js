// Usage: node send-xrpl.js <nftokenId> <ignored> <receiverAddress>  -> prints JSON {tx, state, net}
// XRP Ledger NFTs move by offer: this creates a free sell offer addressed only to the receiver, who must accept it.
// The NFT must have been minted with the transferable flag (mint-xrpl.js in v13 does this).
const xrpl = require("xrpl");
function need(n) { const v = process.env[n]; if (!v) { console.error("Missing environment variable " + n); process.exit(2); } return v; }
(async () => {
  const [id, , to] = process.argv.slice(2);
  if (!/^[0-9A-F]{64}$/i.test(id || "") || !/^r[1-9A-HJ-NP-Za-km-z]{24,34}$/.test(to || "")) { console.error("Bad arguments"); process.exit(2); }
  const net = process.env.XRPL_NETWORK || "testnet";
  const client = new xrpl.Client(process.env.XRPL_URL || (net === "mainnet" ? "wss://xrplcluster.com" : "wss://s.altnet.rippletest.net:51233"));
  const wallet = xrpl.Wallet.fromSeed(need("XRPL_SEED"));
  await client.connect();
  try {
    const prepared = await client.autofill({ TransactionType: "NFTokenCreateOffer", Account: wallet.address, NFTokenID: id, Amount: "0", Flags: 1, Destination: to });
    const signed = wallet.sign(prepared);
    const res = await client.submitAndWait(signed.tx_blob);
    const r = res.result.meta && res.result.meta.TransactionResult;
    if (r !== "tesSUCCESS") throw new Error("XRP Ledger result: " + r + " (older NFTs minted without the transferable flag cannot be sent)");
    console.log(JSON.stringify({ tx: signed.hash, state: "offered", net }));
  } finally { await client.disconnect(); }
  process.exit(0);
})().catch(e => { console.error(e.message); process.exit(1); });
