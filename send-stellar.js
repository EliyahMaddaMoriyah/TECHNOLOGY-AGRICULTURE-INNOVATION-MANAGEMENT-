// Usage: node send-stellar.js <CODE:ISSUER> <ignored> <receiverAddress>  -> prints JSON {tx, state, net}
// The receiver must already have a trustline for the asset. The sender's trustline is closed afterwards to free its reserve.
const { Horizon, Keypair, Asset, Operation, TransactionBuilder, Networks, BASE_FEE } = require("@stellar/stellar-sdk");
function need(n) { const v = process.env[n]; if (!v) { console.error("Missing environment variable " + n); process.exit(2); } return v; }
(async () => {
  const [ci, , to] = process.argv.slice(2);
  const m = /^([A-Z0-9]{1,12}):(G[A-Z2-7]{55})$/.exec(ci || "");
  if (!m || !/^G[A-Z2-7]{55}$/.test(to || "")) { console.error("Bad arguments"); process.exit(2); }
  const net = process.env.STELLAR_NETWORK || "testnet";
  const server = new Horizon.Server(net === "mainnet" ? "https://horizon.stellar.org" : "https://horizon-testnet.stellar.org");
  const dist = Keypair.fromSecret(need("STELLAR_DISTRIBUTOR_SECRET"));
  const asset = new Asset(m[1], m[2]);
  const account = await server.loadAccount(dist.publicKey());
  const tx = new TransactionBuilder(account, { fee: BASE_FEE, networkPassphrase: net === "mainnet" ? Networks.PUBLIC : Networks.TESTNET })
    .addOperation(Operation.payment({ destination: to, asset: asset, amount: "0.0000001" }))
    .addOperation(Operation.changeTrust({ asset: asset, limit: "0" }))
    .setTimeout(60).build();
  tx.sign(dist);
  const res = await server.submitTransaction(tx);
  console.log(JSON.stringify({ tx: res.hash, state: "sent", net }));
  process.exit(0);
})().catch(e => { console.error((e.response && e.response.data && JSON.stringify(e.response.data.extras || e.response.data)) || e.message); process.exit(1); });
