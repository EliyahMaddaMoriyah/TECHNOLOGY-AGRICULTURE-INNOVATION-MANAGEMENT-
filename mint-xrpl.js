// Usage: node mint-xrpl.js TAIM-B-0001 <64-char ledger hash>  -> prints JSON {token, serial, tx, net}
// Mints one native XRP Ledger NFT (XLS-20). The URI holds the batch code and ledger hash.
const xrpl = require("xrpl");
function need(n) { const v = process.env[n]; if (!v) { console.error("Missing environment variable " + n); process.exit(2); } return v; }
(async () => {
  const [batch, hash, metaUrl] = process.argv.slice(2);
  if (!/^TAIM-B-\d{4,}$/.test(batch || "") || !/^[0-9a-f]{64}$/.test(hash || "")) { console.error("Bad arguments"); process.exit(2); }
  const net = process.env.XRPL_NETWORK || "testnet";
  const url = process.env.XRPL_URL || (net === "mainnet" ? "wss://xrplcluster.com" : "wss://s.altnet.rippletest.net:51233");
  const wallet = xrpl.Wallet.fromSeed(need("XRPL_SEED"));   // keep the seed on the server only
  const client = new xrpl.Client(url);
  await client.connect();
  try {
    const prepared = await client.autofill({ TransactionType: "NFTokenMint", Account: wallet.address, NFTokenTaxon: 0,
      Flags: 9,   // 1 = burnable by the issuer, 8 = transferable (needed so the issuer can send it to a buyer)
      URI: xrpl.convertStringToHex(metaUrl || ("taim:" + batch + ":" + hash)) });   // a link to the metadata file (XLS-24)
    const signed = wallet.sign(prepared);
    const res = await client.submitAndWait(signed.tx_blob);
    const meta = res.result.meta;
    if (!meta || meta.TransactionResult !== "tesSUCCESS") throw new Error("XRP Ledger result: " + (meta && meta.TransactionResult));
    const id = meta.nftoken_id || (xrpl.getNFTokenID ? xrpl.getNFTokenID(meta) : null);
    if (!id) throw new Error("Minted, but the NFT id was not returned. Look up transaction " + signed.hash + " on the XRPL explorer before retrying.");
    console.log(JSON.stringify({ token: id, serial: null, tx: signed.hash, net: net }));
  } finally { await client.disconnect(); }
  process.exit(0);
})().catch(e => { console.error(e.message); process.exit(1); });
