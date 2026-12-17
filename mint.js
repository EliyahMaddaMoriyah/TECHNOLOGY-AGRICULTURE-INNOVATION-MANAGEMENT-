// Usage: node mint.js TAIM-B-0001 <64-char ledger hash>   -> prints JSON {token, serial, tx, net}
const { TokenMintTransaction } = require("@hashgraph/sdk");
const { connect } = require("./common");
(async () => {
  const [batch, hash, metaUrl] = process.argv.slice(2);
  if (!/^TAIM-B-\d{4,}$/.test(batch || "") || !/^[0-9a-f]{64}$/.test(hash || "")) { console.error("Bad arguments"); process.exit(2); }
  const tokenId = process.env.TAIM_TOKEN_ID;
  if (!tokenId) { console.error("Missing TAIM_TOKEN_ID (run create-token.js first)"); process.exit(2); }
  const { client, key, net } = connect();
  const metadata = Buffer.from(metaUrl || (batch + "|" + hash));   // a link to the metadata file; Hedera allows at most 100 bytes
  if (metadata.length > 100) throw new Error("The public web address is too long for Hedera NFT data (100 bytes at most). Use a shorter PUBLIC_BASE_URL.");
  const tx = await new TokenMintTransaction().setTokenId(tokenId).addMetadata(metadata).freezeWith(client).sign(key);
  const resp = await tx.execute(client);
  const receipt = await resp.getReceipt(client);
  const [acct, ts] = resp.transactionId.toString().split("@");
  const [sec, nano] = ts.split(".");
  console.log(JSON.stringify({ token: tokenId, serial: Number(receipt.serials[0].toString()), tx: acct + "-" + sec + "-" + nano, net }));
  process.exit(0);
})().catch(e => { console.error(e.message); process.exit(1); });
