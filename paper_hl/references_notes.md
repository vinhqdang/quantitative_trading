# Reference verification notes (entries are in references_verified.bib)

Verification codes: **CR** = DOI resolved via Crossref API (title, authors, venue, year, volume/pages read from the Crossref record); **arXiv** = record read via the arXiv API; **HF** = Hugging Face dataset API; **WEB** = page fetched (HTTP 200, page title matched). Notes use only the abstract or metadata. Published versions are cited where Crossref confirmed them; otherwise the working-paper version is cited.

## 1. Trade-based manipulation (theory and measurement)
- allen1992stock: CR 10.1093/rfs/5.3.503. Review of Financial Studies 5(3), 503-529; theory of stock-price manipulation by a large trader.
- kyle2008define: CR 10.1257/aer.98.2.274. AER P&P 98(2); proposes a definition of illegal price manipulation.
- aggarwal2006stock: CR 10.1086/503652. Journal of Business 79(4); theory and evidence on stock market manipulation (the SSRN working-paper abstract was not read).
- comerton2011measuring: CR 10.1016/j.jfi.2010.03.003. J. Financial Intermediation 20(2); measures closing-price manipulation.
- comerton2014stock: CR 10.1093/rof/rfs040. Review of Finance 18(1), 23-66; prevalence and determinants of stock price manipulation. Crossref shows online-first 2013, volume year 2014.
- putnins2012market: CR 10.1111/j.1467-6419.2011.00692.x. J. Economic Surveys 26(5); survey of the market manipulation literature.
- jarrow1992market: CR 10.2307/2331322. JFQA 27(3); title and venue only. Added as classic theory on manipulation, bubbles, corners and short squeezes.

## 2. Crypto pump-and-dump and manipulation
- kamps2018moon: CR 10.1186/s40163-018-0093-5. Crime Science 7; defines and detects cryptocurrency pump-and-dumps.
- li2025cryptocurrency: CR 10.1017/s0022109025000201. JFQA 60(8?) pp. 3622-3659; published version of the Li, Shin, Wang paper (volume 60, pages as in Crossref).
- li2018cryptocurrency: CR 10.2139/ssrn.3267041. SSRN working-paper version of the above; drop one of the two when citing.
- hamrick2021examination: CR 10.1016/j.ipm.2021.102506. Information Processing & Management 58(4); examines the cryptocurrency pump-and-dump ecosystem. This is the IP&M paper you meant.
- xu2019anatomy: arXiv 1811.10109 (journal-ref: 28th USENIX Security Symposium, 2019, pp. 1609-1625). Abstract: empirical study of 412 pump-and-dump activities organized in Telegram channels. The DOI listed by arXiv (10.5555/3361338.3361450) did not resolve through Crossref or doi.org, so no doi field is given.
- lamorgia2023doge: CR 10.1145/3561300. ACM Trans. Internet Technology 23; analysis and detection of pump-and-dump manipulations.
- dhawan2023wolf: CR 10.1093/rof/rfac051. Review of Finance 27(3), 935-975 (online 2022); pump-and-dump manipulation in crypto markets.
- griffin2020bitcoin: CR 10.1111/jofi.12903. J. Finance 75(4); Tether issuance and Bitcoin prices.
- gandal2018price: CR 10.1016/j.jmoneco.2017.12.004. J. Monetary Economics 95, 86-96; suspicious trading at Mt. Gox and its effect on Bitcoin price.

## 3. Wash trading / fake volume
- cong2023wash: CR 10.1287/mnsc.2021.02709. Management Science 69(11), 6427-6454. The Crossref record lists three authors (Cong, Li, Tang) at the search-result level; the BibTeX author list is as returned by the DOI record. Check the published author list against the journal page before submission.
- amiram2025trading: CR 10.1287/mnsc.2021.02903. Management Science 71; "Trading Volume Manipulation and Competition Among Centralized Crypto Exchanges" (the published title of Amiram, Lyandres, Rabetti).
- aloosh2024direct: CR 10.1287/mnsc.2021.01448. Management Science 70; Bitcoin wash trading evidence. Added.
- victor2021detecting: CR 10.1145/3442381.3449824. WWW 2021; detecting and quantifying wash trading on decentralized exchanges.
- pennec2021wash: CR 10.1016/j.frl.2021.101982. Finance Research Letters 43; wash trading at crypto exchanges. Added.

## 4. Perpetual futures, leverage, liquidations
- he2022fundamentals: CR 10.2139/ssrn.4301150. SSRN working paper; the SSRN record lists He, Manela, Ross, von Wachter. No journal version was found; cited as a working paper.
- ackerer2024perpetual: CR 10.3386/w32936. NBER Working Paper 32936 (Ackerer, Hugonnier, Jermann), 2024; derives no-arbitrage prices of perpetual futures (SSRN 4603820 abstract). A Mathematical Finance publication could not be verified, so it is not claimed.
- alexander2020bitmex: CR 10.1002/fut.22050. J. Futures Markets 40(1), 23-43; BitMEX derivatives lead spot prices on major exchanges (abstract). Authors are Alexander, Choi, Park, Sohn.
- soska2021towards: CR 10.1145/3442381.3450059. WWW 2021; case study of BitMEX (Soska, Dong, Khodaverdian et al.).
- lim2026anatomy: CR 10.1504/ijbc.2026.157782. Int. J. Blockchains and Cryptocurrencies 7(4), 374-400; minute-level evidence on the October 2025 crash (SSRN 6579278 abstract: Bitcoin fell 12.6% in ten minutes on Binance on 10 Oct 2025). Low-profile journal; use cautiously.
- zhang2026anatomy: CR 10.2139/ssrn.7718598. SSRN working paper; abstract: on Hyperliquid, twenty ETH cascades produced 82,485 forced account closures and $675 million in losses, using public account-level data. Highly relevant.

## 5. Auto-deleveraging, insurance funds, loss socialization
- chitra2025autodeleveraging: arXiv 2512.01112. Abstract: ADL is a last-resort loss-socialization mechanism; first formal study of it.
- chitra2026autodeleveraging: arXiv 2602.15182. Abstract: formalizes ADL as a sequential control problem.
- campbell2026risk: arXiv 2603.15963. Abstract: ADL as a critical but understudied component of risk management on crypto futures exchanges.

## 6. DeFi attacks and oracle manipulation
- qin2021attacking: CR 10.1007/978-3-662-64322-8_1. Financial Cryptography and Data Security (FC 2021), LNCS; flash-loan attacks on DeFi.
- daian2020flash: CR 10.1109/sp40000.2020.00040. IEEE S&P 2020; frontrunning in DEXs, miner extractable value.
- zhou2023sok: CR 10.1109/sp46215.2023.10179435. IEEE S&P 2023; SoK on DeFi attacks.
- xi2024pomabuster: CR 10.1109/sp54263.2024.00257. IEEE S&P 2024; detecting price-oracle manipulation attacks.
- caldarelli2021blockchain: CR 10.3390/app11167572. Applied Sciences 11(16); multivocal review of the oracle problem in DeFi.

## 7. Address clustering, Sybil and entity heuristics
- victor2020address: CR 10.1007/978-3-030-51280-4_33. FC 2020, LNCS; address clustering heuristics for Ethereum.
- meiklejohn2013fistful: CR 10.1145/2504730.2504747. IMC 2013; characterizing Bitcoin payments and clustering.
- messias2023airdrops: arXiv 2312.02752. Abstract: comprehensive study of airdrops (effectiveness, user engagement). Preprint only.
- liu2022fighting: arXiv 2209.04603. Title and metadata only (arXiv list); preprint.
- ding2026beyond: CR 10.1145/3858063.3858795 (also arXiv 2611.05218). ICAIF 2026; Hyperliquid Level-4 data exposes persistent pseudonymous wallet addresses; uses wallet identity as a feature for return prediction. Very relevant to account-level work on Hyperliquid.

## 8. Surveillance, anomaly detection, evaluation without labels, class imbalance
- lee2013microstructure: CR 10.1016/j.finmar.2012.05.004. J. Financial Markets 16(2); spoofing traders (Lee, Eom, Park).
- cartea2020spoofing: CR 10.1080/1350486x.2020.1726783. Applied Mathematical Finance 27(1-2), 67-98. Note: the journal is Applied Mathematical Finance, not SIAM J. Financial Math as in your note.
- tao2022detecting: CR 10.1080/14697688.2022.2059390. Quantitative Finance 22(8); spoofing detection in HFT. The Crossref author list (Tao, Day, Ling, ...) comes from the record; verify authors on the journal page.
- saito2015precision: CR 10.1371/journal.pone.0118432. PLOS ONE 10(3); precision-recall vs ROC on imbalanced data.
- davis2006relationship: CR 10.1145/1143844.1143874. ICML 2006; relationship between PR and ROC curves.
- bolton2002statistical: CR 10.1214/ss/1042727940. Statistical Science 17(3); statistical fraud detection review.
- chandola2009anomaly: CR 10.1145/1541880.1541882. ACM Computing Surveys 41(3); anomaly detection survey.
- goldstein2016comparative: CR 10.1371/journal.pone.0152173. PLOS ONE 11(4); comparative evaluation of unsupervised anomaly detection algorithms.
- brunnermeier2005predatory: CR 10.1111/j.1540-6261.2005.00781.x. J. Finance 60(4); predatory trading (relevant to forced liquidations).

## 9. Decentralized exchanges and Hyperliquid
- capponi2025liquidity: CR 10.1093/rfs/hhaf046. Review of Financial Studies 38; liquidity provision on blockchain DEXs. This is the published title of Capponi & Jia.
- barbon2026quality: CR 10.1287/mnsc.2024.07703. Management Science 72; quality of crypto markets, centralized vs decentralized exchanges.
- lehar2025decentralized: CR 10.1111/jofi.13405. J. Finance 80(1), 321-374; Uniswap AMM as a decentralized exchange. Journal of Finance, not RFS.
- aspris2021decentralized: CR 10.1016/j.irfa.2021.101845. International Review of Financial Analysis 77, 101845 (the target journal); DEX "wild west". Not Finance Research Letters as in your note; the fourth author in your note did not appear in the Crossref record.
- albers2026open: CR 10.2139/ssrn.6465720. SSRN; "An Open Book: Level 4 Order Book Data from the Hyperliquid Exchange"; authors Albers, Cucuringu, Howison, Shestopaloff. Abstract: dataset from a non-validating node capturing the complete order placement and cancellation history. First author is Albers, as you recalled; the year is 2026.
- barone2026sunshine: arXiv 2606.15715. Market impact and adverse selection on Hyperliquid (abstract is about pre-announcement/disclosure of large traders' intentions).

## 10. Data and documentation (web references)
- hydromancer2026reservoir: HF API (id Hydromancer/hyperliquid-reservoir, license cc-by-4.0, last modified 2026-11-19). Covers 18 Nov 2025 to 17 Nov 2026 trades, order books, liquidations, ADL and positions. Cite with access date December 2026 (instructed 2026-12).
- hyperliquid2026api: WEB https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api, title "API".
- hyperliquid2026liquidations: WEB .../trading/liquidations. States that liquidations use the mark price, which combines external CEX prices with Hyperliquid's book state.
- hyperliquid2026adl: WEB .../trading/auto-deleveraging. States ADL ensures solvency: if an account value turns negative, opposite-side users are ranked by unrealized pnl and leverage.
- hyperliquid2026hlp: WEB .../vaults/protocol-vaults, title "Protocol vaults" (covers HLP; the page body was not read in detail).
- hyperliquid2026margining: WEB .../trading/margining, title "Margining".
- hyperliquid2026funding: WEB .../trading/funding, title "Funding".

## Looked for but NOT verified or not included
- Ackerer, Hugonnier & Jermann in Mathematical Finance: no published version found; NBER 32936 cited instead.
- Comerton-Forde & Putnins "2014 measuring manipulation": the Review of Finance paper (2014) and J. Financial Intermediation (2011) are both included; no separate third paper found.
- Hamrick et al. 2021 is the IP&M paper (verified); Hamrick et al. ACM CCS-workshop paper exists but was not added.
- Xu & Livshits: the DOI in arXiv metadata does not resolve; cited via arXiv and USENIX journal-ref only.
- Hyperliquid-specific peer-reviewed journal articles: none found. Only SSRN/arXiv items listed above, all working papers (dated 2026).
- Oracle-manipulation papers in finance journals: none found; only security-venue papers are included.
- Airdrop Sybil detection in peer-reviewed venues: only arXiv preprints verified (Messias et al. 2023; Liu and Zhu 2022).
- An exact insurance-fund paper on crypto derivatives: none found beyond the ADL preprints.
- May 2021 crash academic papers: not found.
- Amiram, Lyandres & Rabetti 2020 SSRN version (10.2139/ssrn.3745617) exists; only the published version was kept.
- Kyle & Viswanathan 2008 is a short AER P&P piece; Comerton-Forde & Putnins 2014 JFE is a different paper and was not located.
