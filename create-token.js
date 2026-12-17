// Run ONCE: creates the "TAIM Batch Passport" NFT collection, then prints the token id.
const { TokenCreateTransaction, TokenType, TokenSupplyType } = require("@hashgraph/sdk");
const { connect } = require("./common");
(async () => {
  const { client, key } = connect();
  const tx = await new TokenCreateTransaction()
    .setTokenName("TAIM Batch Passport").setTokenSymbol("TAIMP")
    .setTokenType(TokenType.NonFungibleUnique).setDecimals(0).setInitialSupply(0)
    .setTreasuryAccountId(client.operatorAccountId)   // passports stay in TAIM's account: not transferable until TAIM sends one
    .setSupplyType(TokenSupplyType.Finite).setMaxSupply(100000)
    .setSupplyKey(key.publicKey)
    .freezeWith(client).sign(key);
  const receipt = await (await tx.execute(client)).getReceipt(client);
  console.log("TAIM_TOKEN_ID=" + receipt.tokenId.toString());
  process.exit(0);
})().catch(e => { console.error(e.message); process.exit(1); });
