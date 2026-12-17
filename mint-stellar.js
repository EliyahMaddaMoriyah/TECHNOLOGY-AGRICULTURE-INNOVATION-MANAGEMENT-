// Usage: node mint-stellar.js TAIM-B-0001 <64-char ledger hash>  -> prints JSON {token, serial, tx, net}
// Stellar has no built-in NFT type. This issues exactly 0.0000001 of a uniquely named asset (the smallest
// possible amount), the usual way to make a one-of-one asset, and puts the ledger hash in the transaction memo.
const { Horizon, Keypair, Asset, Operation, TransactionBuilder, Networks, Memo, BASE_FEE } = require("@stellar/stellar-sdk");
function need(n) { const v = process.env[n]; if (!v) { console.error("Missing environment variable " + n); process.exit(2); } return v; }
(async () => {
  const [batch, hash, metaUrl] = process.argv.slice(2);
  if (!/^TAIM-B-\d{4,}$/.test(batch || "") || !/^[0-9a-f]{64}$/.test(hash || "")) { console.error("Bad arguments"); process.exit(2); }
  const net = process.env.STELLAR_NETWORK || "testnet";
  const server = new Horizon.Server(net === "mainnet" ? "https://horizon.stellar.org" : "https://horizon-testnet.stellar.org");
  const passphrase = net === "mainnet" ? Networks.PUBLIC : Networks.TESTNET;
  const issuer = Keypair.fromSecret(need("STELLAR_ISSUER_SECRET"));
  const dist = Keypair.fromSecret(need("STELLAR_DISTRIBUTOR_SECRET"));
  const code = ("T" + hash.slice(0, 11)).toUpperCase();     // 12 characters, unique to this batch's ledger hash
  const asset = new Asset(code, issuer.publicKey());
  const account = await server.loadAccount(dist.publicKey());
  if (account.balances.some(b => b.asset_code === code && b.asset_issuer === issuer.publicKey())) {
    console.error("This batch already has a Stellar asset (" + code + ")"); process.exit(1);
  }
  const builder = new TransactionBuilder(account, { fee: BASE_FEE, networkPassphrase: passphrase })
    .addOperation(Operation.changeTrust({ asset: asset, limit: "0.0000001", source: dist.publicKey() }))
    .addOperation(Operation.payment({ destination: dist.publicKey(), asset: asset, amount: "0.0000001", source: issuer.publicKey() }));
  // Wallets find the picture through the issuer's home domain (stellar.toml, served by this server). A domain can be 32 characters at most.
  const host = metaUrl ? new URL(metaUrl).host : "";
  if (host && host.length <= 32) builder.addOperation(Operation.setOptions({ homeDomain: host, source: issuer.publicKey() }));
  else if (host) console.error("Note: the web address is longer than 32 characters, so Stellar wallets will not find the picture.");
  const tx = builder.addMemo(Memo.hash(hash)).setTimeout(60).build();
  tx.sign(dist); tx.sign(issuer);
  const res = await server.submitTransaction(tx);
  console.log(JSON.stringify({ token: code + ":" + issuer.publicKey(), serial: null, tx: res.hash, net: net }));
  process.exit(0);
})().catch(e => { console.error((e.response && e.response.data && JSON.stringify(e.response.data.extras || e.response.data)) || e.message); process.exit(1); });
