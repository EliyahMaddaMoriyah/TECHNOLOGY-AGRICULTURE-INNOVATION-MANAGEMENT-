// Usage: node send-hedera.js <tokenId> <serial> <receiverAccountId>  -> prints JSON {tx, state, net}
// The receiver must already be associated with the token (or have a free automatic-association slot).
const { TransferTransaction, NftId, TokenId, AccountId } = require("@hashgraph/sdk");
const { connect } = require("./common");
(async () => {
  const [tokenId, serial, to] = process.argv.slice(2);
  if (!/^0\.0\.\d+$/.test(tokenId || "") || !/^\d+$/.test(serial || "") || !/^0\.0\.\d+$/.test(to || "")) { console.error("Bad arguments"); process.exit(2); }
  const { client, key, net } = connect();
  const tx = await new TransferTransaction()
    .addNftTransfer(new NftId(TokenId.fromString(tokenId), Number(serial)), client.operatorAccountId, AccountId.fromString(to))
    .freezeWith(client).sign(key);
  const resp = await tx.execute(client);
  await resp.getReceipt(client);
  const [acct, ts] = resp.transactionId.toString().split("@");
  const [sec, nano] = ts.split(".");
  console.log(JSON.stringify({ tx: acct + "-" + sec + "-" + nano, state: "sent", net }));
  process.exit(0);
})().catch(e => { console.error(e.message); process.exit(1); });
