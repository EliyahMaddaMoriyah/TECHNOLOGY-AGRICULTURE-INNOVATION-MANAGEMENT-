// SPDX-License-Identifier: MIT
// TRC-721 compatible batch passport. UNTESTED AND UNAUDITED: compile and test it on the Nile test network
// and have it reviewed by a smart contract specialist before using it with real value.
pragma solidity ^0.8.0;

contract TaimPassport {
    string public name = "TAIM Batch Passport";
    string public symbol = "TAIMP";
    address public owner;
    mapping(uint256 => address) private _owners;
    mapping(address => uint256) private _balances;
    mapping(uint256 => string) private _uris;

    event Transfer(address indexed from, address indexed to, uint256 indexed tokenId);

    constructor() { owner = msg.sender; }
    modifier onlyOwner() { require(msg.sender == owner, "owner only"); _; }

    function mint(address to, uint256 tokenId, string calldata uri) external onlyOwner {
        require(to != address(0), "zero address");
        require(_owners[tokenId] == address(0), "already minted");
        _owners[tokenId] = to; _balances[to] += 1; _uris[tokenId] = uri;
        emit Transfer(address(0), to, tokenId);
    }
    function balanceOf(address a) external view returns (uint256) { require(a != address(0), "zero address"); return _balances[a]; }
    function ownerOf(uint256 id) external view returns (address) { address o = _owners[id]; require(o != address(0), "no such token"); return o; }
    function tokenURI(uint256 id) external view returns (string memory) { require(_owners[id] != address(0), "no such token"); return _uris[id]; }
    function supportsInterface(bytes4 i) external pure returns (bool) { return i == 0x01ffc9a7 || i == 0x80ac58cd || i == 0x5b5e139f; }

    // The issuer can point a passport at its hosted picture and data.
    function setTokenURI(uint256 id, string calldata uri) external onlyOwner {
        require(_owners[id] != address(0), "no such token");
        _uris[id] = uri;
    }

    // The issuer can send a passport to a buyer. After that, only the issuer can move it again.
    function adminTransfer(address to, uint256 tokenId) external onlyOwner {
        address from = _owners[tokenId];
        require(from != address(0), "no such token");
        require(to != address(0), "zero address");
        _balances[from] -= 1; _balances[to] += 1; _owners[tokenId] = to;
        emit Transfer(from, to, tokenId);
    }

    // Passports certify a batch and stay with the issuer, so every transfer or approval is refused.
    function transferFrom(address, address, uint256) external pure { revert("not transferable"); }
    function safeTransferFrom(address, address, uint256) external pure { revert("not transferable"); }
    function safeTransferFrom(address, address, uint256, bytes calldata) external pure { revert("not transferable"); }
    function approve(address, uint256) external pure { revert("not transferable"); }
    function setApprovalForAll(address, bool) external pure { revert("not transferable"); }
    function getApproved(uint256) external pure returns (address) { return address(0); }
    function isApprovedForAll(address, address) external pure returns (bool) { return false; }
}
