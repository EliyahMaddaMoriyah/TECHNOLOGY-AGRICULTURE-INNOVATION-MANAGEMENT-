const { Client, AccountId, PrivateKey } = require("@hashgraph/sdk");
function need(n) { const v = process.env[n]; if (!v) { console.error("Missing environment variable " + n); process.exit(2); } return v; }
function connect() {
  const id = AccountId.fromString(need("HEDERA_ACCOUNT_ID"));
  const raw = need("HEDERA_PRIVATE_KEY");
  // Accounts made on portal.hedera.com are ECDSA by default. Set HEDERA_KEY_TYPE=ED25519 if yours is not.
  const key = process.env.HEDERA_KEY_TYPE === "ED25519" ? PrivateKey.fromStringED25519(raw) : PrivateKey.fromStringECDSA(raw);
  const net = process.env.HEDERA_NETWORK || "testnet";
  const client = net === "mainnet" ? Client.forMainnet() : Client.forTestnet();
  client.setOperator(id, key);
  return { client, key, net };
}
module.exports = { connect };
