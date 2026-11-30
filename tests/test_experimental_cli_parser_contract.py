"""Parser grammar checks; these never dispatch a CLI command."""
import ast
import hashlib
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
# ---- HISTORICAL RECORDS (preserved evidence; never accepted as current pins) ----
# Seven-route CLI pin (CRLF), valid for that source snapshot only.
HISTORICAL_SEVEN_ROUTE_CLI_HASH = "e45b9d696d1fa63730b223bb6c7d43d5093f9aee42fb84cb498dad4112096fe1"
HISTORICAL_SEVEN_ROUTES = ("validate", "inspect", "init", "rehash", "add", "schema", "adapters")
# Exact reviewed 22-route CLI bytes in LF and CRLF checkout forms.
# D17-S1R5 static writer-route review, independently adjudicated in D17-S1R6.
HISTORICAL_22_ROUTE_CLI_HASH = frozenset({
    "a4cd86ac0903b4827bf7a846949a253d3d8e1aff9a02602e12ea95512d3a03e6",  # LF
    "ba6bd580723f1b1ad7bccda0a0379a09d210d5cf46e43b9800e54383f56338a6",  # CRLF
})
HISTORICAL_22_ROUTES = ("validate", "inspect", "compare", "leaderboard", "matrix", "run", "claim", "lineage",
                        "impact", "coverage", "coverage-gate", "fingerprint", "fingerprint-compare",
                        "coverage-diff", "review-diff", "impact-diff", "review-gate",
                        "init", "rehash", "add", "schema", "adapters")
# Exact reviewed 23-route CLI bytes in LF and CRLF checkout forms: the 22-route
# snapshot plus validate-batch, registered directly after validate.
# HISTORICAL RECORD for RG-IND11-PC4 (2026-11-09), valid for that source snapshot only.
HISTORICAL_23_ROUTE_CLI_HASH = frozenset({
    "500148e36b7b08f2e24910c7dce6df8d6704322dff511d44618d8dbc60521ba2",  # LF
    "63886e751054cb49e92341bed976e1b4ac684f95f98e6166081eaf407a83b7a5",  # CRLF
})
HISTORICAL_23_ROUTES = ("validate", "validate-batch", "inspect", "compare", "leaderboard", "matrix", "run", "claim",
                        "lineage", "impact", "coverage", "coverage-gate", "fingerprint", "fingerprint-compare",
                        "coverage-diff", "review-diff", "impact-diff", "review-gate",
                        "init", "rehash", "add", "schema", "adapters")
# Exact reviewed 24-route CLI bytes in LF and CRLF checkout forms: the historical
# 23 plus the experimental comparability route, registered directly after compare.
# M9-COMPARABILITY-STAGE2B-R1 (2026-11-10); HISTORICAL RECORD for that snapshot only.
HISTORICAL_24_ROUTE_CLI_HASH = frozenset({
    "a4a4b921921f5e8fe1b04ca79d40e5dcffb2678e28ad5a0313ff6c3f25c3f147",  # LF
    "83c2dbfa6cccbd9e5c505d2cef6d244901179caf67ba70054dc2dfde6b2d2d3a",  # CRLF
})
HISTORICAL_24_ROUTES = ("validate", "validate-batch", "inspect", "compare", "comparability", "leaderboard", "matrix", "run",
                        "claim", "lineage", "impact", "coverage", "coverage-gate", "fingerprint",
                        "fingerprint-compare", "coverage-diff", "review-diff", "impact-diff", "review-gate",
                        "init", "rehash", "add", "schema", "adapters")
# Exact reviewed 25-route CLI bytes in LF and CRLF checkout forms: the historical
# 24 plus the explicit migrate route, registered directly after init.
# M9-COMPARABILITY-STAGE3B-2C1 (2026-11-11); HISTORICAL RECORD for that snapshot only.
HISTORICAL_25_ROUTE_CLI_HASH = frozenset({
    "749a6a7270216417d278524453a3e582767e4c48e4111c2debd0ce5261abcffd",  # LF
    "08361a545733bf1ea8dbf31efcb69229defe23039af2491bf5e1b109f46e105f",  # CRLF
})
HISTORICAL_25_ROUTES = ("validate", "validate-batch", "inspect", "compare", "comparability", "leaderboard", "matrix", "run",
                        "claim", "lineage", "impact", "coverage", "coverage-gate", "fingerprint",
                        "fingerprint-compare", "coverage-diff", "review-diff", "impact-diff", "review-gate",
                        "init", "migrate", "rehash", "add", "schema", "adapters")
# Exact reviewed 26-route CLI bytes in LF and CRLF checkout forms: the historical
# conditions snapshot, before the public read-only directory flag.
# M42-SCANNER-S3B (2026-11-12) superseded these; HISTORICAL RECORD only.
HISTORICAL_26_ROUTE_CLI_HASH = frozenset({
    # Schema coverage (2026-11-16): conditions and comparability accept 0.2-0.10;
    # the per-version conditions refusal texts were removed. Historical only.
    "c13658e807a6b21ae28360f1c8dc48a93077c78c4803387cec9324b641991fc6",  # LF
    "c59b4a93475c9cac0f73179051c0ead21103fc0285cee514e0f8fa7ce6226ccb",  # CRLF
    # Slice H (2026-11-16): schema 0.10 TF2 media added the two locator kinds, the
    # flag and the 0.10 texts/targets. Historical; superseded by the current pin.
    "71baf1cc8c9f1a494627864dea3bd5022936415fea29be6755adcd07a9276186",  # LF
    "3d624a385130853a5c9c5daa1999f5993d1910c39d67734cbb202e58a0d046f3",  # CRLF
    # Slice G (2026-11-16): schema 0.9 tensors added --include-tensors, the 0.9
    # init/conditions texts and the 0.9 migrate targets. Historical; superseded
    # by the current pin.
    "35762de77f57cf304ab5a189460a3b11b75b79fc846b3e892255d80fab44ada2",  # LF
    "67aadf4aef0f9044cb1d18c1e920314bc2c70240067f6740cdfcfc51b0e895e1",  # CRLF
    # Slice F (2026-11-16): the media gate added --include-images/--include-audio,
    # the 0.8 init refusal, the 0.8 conditions text and the 0.8 migrate targets.
    # Historical record; superseded by the current pin.
    "c5c417cbe9040e27d595bd614467b7cfc1e22ababc5b93e6160f4db85cfe4397",  # LF
    "2649c8f5e194017b45968630eb858bc3da57e50bae090eaf99825eef4e41d9b1",  # CRLF
    # Slice D accepted 26-route bytes before the multi-file/tags gate.
    "37ca37bf0f32fd45ffe9a10acf24ef5bae5ef3a2244b5dab8d40fcd117c22980",  # LF
    "97a89251f71f5255ee4dd68b47d3c401abb4b8e352385140c3ce143255740d19",  # CRLF
    # Artifact removal (2026-11-18): the artifact authoring action gained
    # remove; the route surface is unchanged. Historical; superseded by the
    # current pin.
    "5ed27754aae90b2885db7078fc482b93855cb211a2e530185155516df5e84012",  # LF
    "91bd14e75053bc927d13283000b0e94e007999119d664c9db7844a2f207172a7",  # CRLF
    # Artifact removal current pair, now historical after closed-output handling.
    "6eb94c1abbd58df9bf3da6b4f1d39c4a8c6da32e5f7a3c9dc2df33a423171e1a",  # LF
    "3f5e5cc50435a07f834c6e9adb3ee37be1c731cdda679a2f15e709776124317e",  # CRLF
    # Budget tag summary pair, now historical after TensorBoard refresh.
    "8b64d752f1693016682de829c56e88843e594e27efd778c3381c45937e343742",  # LF
    "90298f52b04fef202cb839a042b3a95b41856a82c7678e3a4d000a11fe9aebcd",  # CRLF
    # TensorBoard refresh pair, now historical after suffix normalization.
    "4ad9cf1b4c4af13f2f4cabf1e07582de1ba02727a29eb27410aab2e5d77998fb",  # LF
    "33fa92f0739e35aa9f10437f7df904792cc659698a19f86ccdfa1710c3c8b44c",  # CRLF
    # Suffix normalization pair, now historical after schema 0.11 volatile guard.
    "ab5d8530d1bd97859ec95094397132de1faf7a02c6bb79b74c9c4117a065fd44",  # LF
    "2fa8cd76d618595eb3b34937da67fbb78439867567fb5df74a68829069155958",  # CRLF
    # Schema 0.11 volatile guard pair, now historical after db-import errors.
    "de91024c80117ed694f4cd212001eb7b2ccfdbb3eb7e6e6c714c0e4fb509ae08",  # LF
    "736da050db3bfb44549069b0be64bf8340ebe14061b39c401e58cf5bc9db2402",  # CRLF
    # db-import error containment pair, now historical after writer containment.
    "c4ad10376fc341a00e0dd591fd7b7ecbeb5215264337a64ff03e35c96f6020dc",  # LF
    "b5fbc7ec609b6c54befecb5e6c101405995697ce425679651a410374b94405d3",  # CRLF
    # db-import writer containment pair, now historical after artifact results.
    "cb9e8ca85304545bcd8eb433883fefc0d91f9619f6f017dbbea0fc604c3be04d",  # LF
    "ad277822a6bae89bb463db4f8a73e698670e6ba88fe095d93313ec2732de37bf",  # CRLF
    # Closed-output handling, now historical after the budget-summary text.
    "15bdc51f3dc5655a4c289bb6681e8cb297e960de13a26fed309e2c50c7a20601",  # LF
    "2b599651e40b68b1ade7ecc0d57d100ee15876b77738d9b28a603c18a75bccf9",  # CRLF
    "59e42297c6387012a33e73e008f376766871a9235e37f58982c92cd5c46ee340",  # LF
    "cbfc3de10aa22996eaa66646516116ec4ea0dd37e2f6d86e7144f05b857e1a7d",  # CRLF
    # M47-S4-2A G4-2a 3rd review fix (2026-11-12): superseded by the 4th review
    # fix. Historical record only; must never be accepted as the current pin.
    "139c374f7fb19476b94918f33aa5bff482230eb0d585fa5f839b6cd18a796c38",  # LF
    "df4be14124ce6f93f883e1a9585e47d501efd53fe98bd1c393b564ca95922e75",  # CRLF
    # M48-S4-2B first review bytes (2026-11-12): superseded after G4-2b review
    # (phase-3 output and preparation sanitizer fixes). Historical record only.
    "3f2a17f9fdee7e5499dc6c63478a91062265849b8fd2722042422403150d09b4",  # LF
    "460778025e53f74815d07019040be0dcfaf5976d0c9c6b2d45de9aab12b2ffcb",  # CRLF
    # M48-S4-2B second review bytes (2026-11-12): superseded by the sanitized
    # manifest-path fallback and single-emission rendering. Historical only.
    "d39d2a242883d203919e5448b4a882d4d1ca618ae95d7575d70f1fbe3ae066cb",  # LF
    "abc1b8e9af88fe2a9703f2c46a9d6fbb3fb7f0fb1ed16cd2cc970373cf83d673",  # CRLF
    # M48-S4-2B third review bytes (2026-11-12): superseded by the dry-run
    # sanitizer, classifier precision and rehash-wrapper pins. Historical only.
    "742b9f3f389d71ed75784c42c9000b960f52ffa7cd9395f170f8c902d15188c5",  # LF
    "5518aa4bf78f627023eeeb534cd8715f61683809747681efbaeead052f4ef0bf",  # CRLF
    # M48-S4-2B delivered bytes (2026-11-12): superseded by the truthful
    # manifest reason pre-check and schema-0.2 coverage. Historical only.
    "ee77af201d548805a20697ee347a31cac538fcc7332cd1c669f8b020439725e3",  # LF
    "c9fd41148e982d6437ec2d67fd84a583114ea5c4210b09d4701080c336e95534",  # CRLF
    # M48-S4-2B polish bytes (2026-11-12): superseded by the FIFO-safe
    # pre-check and filesystem-first order. Historical only.
    "e6badf77cc8c5baa857930b155f014c87917bb5ea1783424d70515fd74045610",  # LF
    "6954e76deea8ed66c2ec9ef63bff8cbc7f5ad2e3efcfd01945e75dc30f70d9a2",  # CRLF
    # M48-S4-2B FIFO-safe bytes (2026-11-12): superseded by the dangling-alias
    # classifier correction. Historical only.
    "a5a5fdc306fec88c643401dfa6d2061cf63902cdeec061ae6465917d77b57cd4",  # LF
    "955edbf9b814bbea6d0a5b8e112da7b1186886dae2b9fa1490716caa79146cb6",  # CRLF
    # M48-S4-2B dangling-fixed bytes (2026-11-12): superseded by the non-blocking
    # dry-run and held-descriptor loads. Historical only.
    "11102f575dcb9f0d8d3824f48234ceff9277eec41504e035b71ecf830005cd12",  # LF
    "f684ab09adcaa96820fad8070a50535a2fb348d725cada5ac685122cfc1a1b1e",  # CRLF
    # M48-S4-2B FIFO-completion bytes (2026-11-12): superseded by the
    # shared-loader FIFO fix and the dry-run docstring correction. Historical only.
    "6204f4600a6a88f30eb2974dd8a5e700b202625d7234077ee8ae7017fe88479d",  # LF
    "3e058e266265e8a0f3c5e4dd63c8b51b931f693237c17b9799cd6341439ed25c",  # CRLF
    # S4 prelude bytes (2026-11-12): superseded by the S6 init 0.2 refusal.
    "cd717cb6d942437dddecbe07a7494c64d7486196a95a2c08cad3365bfce736c7",  # LF
    "00d4a0f2751175d185661df68aebcfcd2db11a243a432a5f909985cdb602db50",  # CRLF
    # Slice D phase 4a (2026-11-14): migrate --to 0.5, the init 0.5 refusal and
    # version-keyed conditions; superseded by the phase 4b volatile hook.
    "acfb857e1e1b0af5963036c4e848e356449f2b7f8fe97e38209675af559e9084",  # LF
    "67ddbd0d38b65038163c107ec5e82cb4666f0788ed769af54bbd16d889ca283b",  # CRLF
    # Pre-qualification 31-route bytes (2026-11-16): superseded by clean refusal
    # of a malformed authoring --file in both CLIs. Historical only.
    "0a12dc964da57d928b9a6e8102c53c85e9cbbe92be1fcaf8fc70d6ec95b14f7e",  # LF
    "7ab929f6b2c454a9b9d9ef137f7e3f81c47134315a361d2a68b68f2edb7c35ca",  # CRLF
    # Qualification first round (2026-11-16): clean --file refusals but no
    # authoring admission lock. Historical only.
    "2ad833db92f66331f20a33380b699716beb05953860d3812d9868768646ecb71",  # LF
    "b78aff513643e346fe95cd788a8ecc5c280fd8644aaa08e75d1497e23085af40",  # CRLF
    # Qualification delivery (2026-11-16): authoring lock and closure fixes.
    # Historical only; superseded by the validate-batch directory opt-in.
    "e3a3ecc71113d3ba8ab204ed22a9fd349829e0000c425d4095681db97a30287f",  # LF
    "d28797e337f43912f619bbffbd505ac740ced5cfb15cb86b34d20129cc7d12f2",  # CRLF
    # Validate-batch directory opt-in (2026-11-16). Historical only; superseded
    # by the schema 0.11 histogram flag.
    "5bea330eec0e94eb77f76931ea1bd06b0e081252c420d76732131c770f8c31e3",  # LF
    "315523ecc6d0ef7472fbca3b3621ca8589fe6a9f5f29c5a5be6ab2d6f6a64428",  # CRLF
})
# Exact reviewed 38-route CLI bytes in LF and CRLF checkout forms: the surface
# before the read-only adapter-tags route. HISTORICAL RECORD for that snapshot
# only; never accepted as the current pin.
HISTORICAL_38_ROUTE_CLI_HASH = frozenset({
    # artifact remove --with-results (2026-11-18): 38-route surface.
    "70ea61c70dbb7b14a57be24fd328e7ded22d238166ed15ccd8e81c9bc4280a96",  # LF
    "90ca3c6a8ab3665c46c1c78382b6dacc0d6af17480c988b11a78305ad58fb22c",  # CRLF
})
# Exact reviewed 39-route CLI bytes in LF and CRLF checkout forms: the surface
# before the schema 0.5-0.11 scalar refresh help text. HISTORICAL RECORD for
# that snapshot only; never accepted as the current pin.
HISTORICAL_39_ROUTE_CLI_HASH = frozenset({
    # adapter-tags read-only route (2026-11-29): 39-route surface.
    "5d05f3c80f3967876438087d213e63bc9d2bfea7d8e45c1a570bc4a7e6d2e835",  # LF
    "f59f4b0575920db2d8e63ec3ba029c363108cf78d42b8451d8fd145c562e0bb5",  # CRLF
    # schema 0.5-0.11 scalar refresh help text (2026-11-29): 39-route surface.
    "dca564bbf50d099fcca89e05a0e455a7714713d527b433c83b7ded3c5d7f7351",  # LF
    "3831f364f6ffcb73a28c900ae975fd16fa9f43ffcebed6fbfb9aa4210031b0b0",  # CRLF
})
HISTORICAL_READER_HASHES = (
    # Capture (2026-11-16): the 30-route reader assertion was updated for capture.
    # Historical only; superseded by READER_HASH.
    "f4b5d38e5d258a4ded9f6821255efbd72266dfa767038596667a4b273f559dec",
    # Manifest authoring (2026-11-16): the 27-route reader assertion was updated
    # for result/evidence/relationship. Historical only; superseded by READER_HASH.
    "9f8f2d41e87f7c5be70d3e8e81bc4ab628b9cf3428a1f75464aba490aa3a6ded",
    # Evidence-aware assessment (2026-11-16): the 26-route reader assertion was
    # updated for the assess route. Historical only; superseded by READER_HASH.
    "e02e60c2f2a1c893c73d32e1d59b3f3ea566ffd2e577f56d060239691c6ee5c4",
    "d1d0bfe3d854ba44e42db8b92b292b49bb408fe8c7bd0442ebbb616c0e0e67d5",  # original reader test
    "8fb6e0fd75b8617f968439c05e108da20eb6089c96310ccd08504b72aa34edfe",  # PC3R2 corrected loader
    # PC4 23-route reader-set assertion (2026-11-09); superseded by the Stage 2b
    # 24-route reader test on 2026-11-11.
    "cb614ec86203f3845fb54e0c1f92f5f2af0d0e3ea1b294d77392b49284e0dde3",
    # M9-COMPARABILITY-STAGE2B-R1 (2026-11-10) 24-route reader-set assertion;
    # superseded by the Stage 3d-2c1 25-route reader test on 2026-11-11.
    "582a27bca1dfe64e1d7aaf2c18376044511431b2c08cc270bbb6581cea604ecc",
    # M9-COMPARABILITY-STAGE3B-2C1 (2026-11-11) 25-route reader-set assertion;
    # superseded by the Stage 3d-3 conditions 26-route reader test on 2026-11-11.
    "aa7eeedadb7495b80a8c551683d759c3195a62d39a3a22025450d2d763bee360",
    # Slice C phase 4a (2026-11-14): the schema 0.4 dispatcher wiring updates
    # this reader test's import assertion; superseded by the current pin.
    "b08c530cb51befc74d23a049f46a4d22a924fbb146233086408b5d5642d9c9a1",
    # The 38-route reader assertion, superseded by the adapter-tags addition.
    "a7364fbdf4470c4f04a218b50e57961221a141f2baa5115c00069cf8c44e7285",
    # The 39-route reader assertion, superseded by the rescan addition.
    "ee55e8524c11f50089148f419c0938ba7e363925b2637019f04acbf94151ad5a",
    # The 40-route reader assertion, superseded by the corrected public
    # surface boundary test.
    "0e5938bdd7559e81cc98c34618c20d52ee57d7941df4e50074f9171ee07c093f",
)
HISTORICAL_READER_DIGEST_23 = (
    "cb614ec86203f3845fb54e0c1f92f5f2af0d0e3ea1b294d77392b49284e0dde3"
)
# ---- CURRENT PROSPECTIVE PINS: M51 locator slice A, 2026-11-12 ----
# Exact reviewed 26-route CLI bytes in LF and CRLF checkout forms. Slice D
# phase 4a (2026-11-14) added migrate --to 0.5, the init 0.5 refusal and the
# version-keyed conditions 0.5 text; phase 4b adds the adapter volatile-target
# hook. The 26-route surface is unchanged. Each
# pin is an exact byte SHA-256. Nothing is normalized during checking. Static
# != plugin safety.
CLI_HASH = frozenset({
    # private-directory containment (2026-11-30): 40-route surface.
    "a71a38933b61e0e7108952b4c1314e0dfe3023013010528d2bc82a1ba283547a",  # LF
    "2f8b07695f29f298ce3e7d5b2b26985fb5300d4873216b411e76b26a0d9cdc69",  # CRLF
})
# Exact reviewed 40-route CLI bytes before the private-directory containment
# change to the database import suffix rule. HISTORICAL RECORD for that
# snapshot only; never accepted as the current pin.
HISTORICAL_40_ROUTE_PRE_CONTAINMENT_CLI_HASH = frozenset({
    # rescan recovery text (2026-11-30): 40-route surface.
    "146cd74a62fce7e8a385f122eb4d68cdfe8bfe50d161cf6ffeadb6c61a2daadb",  # LF
    "9097e02a639986b2e8fde0401e6f9558ff3eeedeed8f0ee37afde28249108da3",  # CRLF
})
# PC3R2 corrected loader plus the PC4, Stage 2b, Stage 3d-2c1 and Stage 3d-3
# route-set reconciliations.
# Exactly one LF digest string: never a collection, no CRLF or historical alternative.
READER_HASH = "7e513295a60cad41ab756d8708cdbadb5e2406c2f75753347d390954a655a64e"
# Exact registration order. Any missing, extra, duplicated or reordered route fails.
ROUTES = ("validate", "validate-batch", "inspect", "compare", "comparability", "assess", "leaderboard", "stats", "matrix", "run", "db-export", "db-check", "db-query", "db-import", "runs", "claim",
          "lineage", "impact", "coverage", "coverage-gate", "fingerprint", "fingerprint-compare",
          "coverage-diff", "review-diff", "impact-diff", "review-gate",
          "result", "evidence", "artifact", "relationship",
          "init", "migrate", "conditions", "capture", "rehash", "add", "schema", "adapters",
          "adapter-tags", "rescan")
# Exact reviewed 39-route CLI bytes in LF and CRLF checkout forms: the surface
# before the rescan route, with and without the schema 0.5-0.11 refresh help
# text. HISTORICAL RECORD for those snapshots only; never accepted as the
# current pin.
HISTORICAL_39_ROUTE_CLI_HASH = frozenset({
    # adapter-tags read-only route (2026-11-29): 39-route surface.
    "5d05f3c80f3967876438087d213e63bc9d2bfea7d8e45c1a570bc4a7e6d2e835",  # LF
    "f59f4b0575920db2d8e63ec3ba029c363108cf78d42b8451d8fd145c562e0bb5",  # CRLF
    # schema 0.5-0.11 scalar refresh help text (2026-11-29): 39-route surface.
    "dca564bbf50d099fcca89e05a0e455a7714713d527b433c83b7ded3c5d7f7351",  # LF
    "3831f364f6ffcb73a28c900ae975fd16fa9f43ffcebed6fbfb9aa4210031b0b0",  # CRLF
})
HISTORICAL_39_ROUTES = ("validate", "validate-batch", "inspect", "compare", "comparability", "assess", "leaderboard", "stats", "matrix", "run", "db-export", "db-check", "db-query", "db-import", "runs", "claim",
                        "lineage", "impact", "coverage", "coverage-gate", "fingerprint", "fingerprint-compare",
                        "coverage-diff", "review-diff", "impact-diff", "review-gate",
                        "result", "evidence", "artifact", "relationship",
                        "init", "migrate", "conditions", "capture", "rehash", "add", "schema", "adapters",
                        "adapter-tags")
# Exact reviewed 40-route CLI bytes in LF and CRLF checkout forms: the rescan
# route before the schema 0.5-0.11 refresh help text. HISTORICAL RECORD for that
# snapshot only; never accepted as the current pin.
HISTORICAL_40_ROUTE_CLI_HASH = frozenset({
    # rescan route, pre-refresh help text (2026-11-29): 40-route surface.
    "2b4e656bd4fd4be89b58328d38554a0da56a6e26981e015f2f5be0b5a0c581e3",  # LF
    "10f18cd48639cf48d00e1008042d82008e0793a47583a934891a8308095d5404",  # CRLF
})
# Exact reviewed 40-route CLI bytes before the database import and export
# guards: the rescan route with the current help text. HISTORICAL RECORD for
# that snapshot only; never accepted as the current pin.
HISTORICAL_40_ROUTE_PRE_DB_GUARD_CLI_HASH = frozenset({
    "c306edbda5bf08acf252d7ea5eb9d35d851b1d998761157300943a0c689a53c8",  # LF
    "0893eceb7bbe5ceff677856cb2ddfa35515cc9a4a74b20a23e29faa54f025522",  # CRLF
})
# Exact reviewed 40-route CLI bytes before the schema 0.2 fingerprint help
# text: the bounded database import and export guards. HISTORICAL RECORD for
# that snapshot only; never accepted as the current pin.
HISTORICAL_40_ROUTE_PRE_FINGERPRINT_V2_CLI_HASH = frozenset({
    "9d4df7e4f5a5d05b577cfebab18dc55fc5d9d4631c9c9cfab9e98e1b3ae46520",  # LF
    "fc685be18128a8e32dbacba16ce50385d5c1ded68a072c8e42b95da9e8833de0",  # CRLF
})
# Exact reviewed 40-route CLI bytes before the export target guard help text:
# the schema 0.2 fingerprint help text. HISTORICAL RECORD for that snapshot
# only; never accepted as the current pin.
HISTORICAL_40_ROUTE_PRE_EXPORT_TARGET_CLI_HASH = frozenset({
    "d59e726e9f325a35b9c4c6ecc3ecceda42b77194d18a0a05b82f55b166a6194d",  # LF
    "e2eba4c7d2a4d78222c6641dab19f15bbb99b34fb2a39a928c4f1da9dcd89082",  # CRLF
})
# Exact reviewed 40-route CLI bytes before the rescan recovery and claim
# reminder texts: the export target guard help text. HISTORICAL RECORD for
# that snapshot only; never accepted as the current pin.
HISTORICAL_40_ROUTE_PRE_RESCAN_RECOVERY_CLI_HASH = frozenset({
    "ed6f0459ca4695769d821a09623702524c598569914c680e51dafe7b9cd7cb43",  # LF
    "6f019dd474c2db62a9acaf2af76683640b5f28d82d06a53723f7bb06d8a182f1",  # CRLF
})
PRIVATE_ROUTE_MARKERS = ("experimental", "sqlite", "stage", "shadow", "witness")


def source(path, *, source_kind):
    # Accepted digests come only from the fixed current pins for a named source
    # category. Callers cannot supply, widen or relabel them; unknown kinds fail closed.
    if source_kind == "cli":
        # Exactly the two reviewed CLI representations (LF, CRLF); fails closed here, not only in the constant test.
        assert type(CLI_HASH) is frozenset and len(CLI_HASH) == 2 and all(type(h) is str for h in CLI_HASH), \
            "CLI pins must be exactly two digest strings"
        bound, accepted = "src/runevidence/cli.py", CLI_HASH
    elif source_kind == "reader":
        assert type(READER_HASH) is str, "reader pin must be exactly one digest string"
        bound, accepted = "tests/test_experimental_staged_reader.py", frozenset({READER_HASH})
    else:
        raise AssertionError(f"unknown source kind: {source_kind!r}")
    assert path == bound, f"{path!r} is not the pinned {source_kind} source"
    assert type(accepted) is frozenset and all(type(h) is str for h in accepted)
    historical = (HISTORICAL_26_ROUTE_CLI_HASH
                  | HISTORICAL_25_ROUTE_CLI_HASH | HISTORICAL_24_ROUTE_CLI_HASH
                  | HISTORICAL_23_ROUTE_CLI_HASH | HISTORICAL_22_ROUTE_CLI_HASH
                  | HISTORICAL_38_ROUTE_CLI_HASH | HISTORICAL_39_ROUTE_CLI_HASH
                  | HISTORICAL_40_ROUTE_CLI_HASH
                  | HISTORICAL_40_ROUTE_PRE_DB_GUARD_CLI_HASH
                  | HISTORICAL_40_ROUTE_PRE_FINGERPRINT_V2_CLI_HASH
                  | HISTORICAL_40_ROUTE_PRE_EXPORT_TARGET_CLI_HASH
                  | HISTORICAL_40_ROUTE_PRE_RESCAN_RECOVERY_CLI_HASH
                  | HISTORICAL_40_ROUTE_PRE_CONTAINMENT_CLI_HASH
                  | {HISTORICAL_SEVEN_ROUTE_CLI_HASH, *HISTORICAL_READER_HASHES})
    assert accepted.isdisjoint(historical), "historical digest offered as a current pin"
    data = (ROOT / path).read_bytes()
    digests = {hashlib.sha256(data).hexdigest()}
    if b"\r\n" in data:
        # Git may check the reviewed LF source out as CRLF on Windows. The pin
        # still names the reviewed LF bytes, so accept that canonical form of
        # the same checkout and nothing else.
        digests.add(hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest())
    assert digests & accepted
    return ast.parse(data)


def test_pinned_parser_structure():
    tree = source("src/runevidence/cli.py", source_kind="cli")
    build = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build_parser")
    calls = [ast.unparse(n.func) for n in ast.walk(build) if isinstance(n, ast.Call)]
    assert set(calls) == {"argparse.ArgumentParser", "parser.add_argument", "parser.add_subparsers",
                          "sub.add_parser", "p.add_argument", "p.set_defaults", "p.add_mutually_exclusive_group",
                          "actions.add_argument",
                          "vol.add_argument", "add_check_args", "add_edit_args", "Path"}
    assert not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id.startswith("cmd_")
                   for n in ast.walk(build))
    found = [n for n in ast.walk(build) if isinstance(n, ast.Call) and ast.unparse(n.func) == "sub.add_parser"]
    routes = [n.args[0].value for n in sorted(found, key=lambda n: (n.lineno, n.col_offset))]
    assert sorted(routes) == sorted(ROUTES) and len(routes) == len(set(routes))
    assert routes == list(ROUTES)
    assert not [r for r in routes if r.startswith("_") or any(m in r.lower() for m in PRIVATE_ROUTE_MARKERS)]


def test_current_contract_preserves_historical_baselines():
    # Constant-only: records how the current contract relates to preserved history.
    assert len(ROUTES) == len(set(ROUTES)) == 40
    assert set(HISTORICAL_SEVEN_ROUTES) <= set(ROUTES)
    assert [r for r in HISTORICAL_24_ROUTES if r != "comparability"] == list(HISTORICAL_23_ROUTES)
    assert [r for r in HISTORICAL_24_ROUTES if r not in ("validate-batch", "comparability")] == list(HISTORICAL_22_ROUTES)
    assert [r for r in HISTORICAL_25_ROUTES if r != "migrate"] == list(HISTORICAL_24_ROUTES)
    assert [r for r in ROUTES if r not in ("migrate", "conditions", "assess", "result", "evidence", "artifact", "stats", "db-export", "db-check", "db-query", "db-import", "runs", "relationship", "capture", "adapter-tags", "rescan")] == list(HISTORICAL_24_ROUTES)
    assert [r for r in HISTORICAL_25_ROUTES if r not in ("validate-batch", "comparability", "migrate")] == list(HISTORICAL_22_ROUTES)
    assert [r for r in ROUTES if r not in ("conditions", "assess", "result", "evidence", "artifact", "stats", "db-export", "db-check", "db-query", "db-import", "runs", "relationship", "capture", "adapter-tags", "rescan")] == list(HISTORICAL_25_ROUTES)
    assert ROUTES[ROUTES.index("validate") + 1] == "validate-batch"
    assert ROUTES[ROUTES.index("compare") + 1] == "comparability"
    assert ROUTES[ROUTES.index("init") + 1] == "migrate"
    assert ROUTES[ROUTES.index("migrate") + 1] == "conditions"
    assert type(CLI_HASH) is frozenset and len(CLI_HASH) == 2 and all(type(h) is str for h in CLI_HASH)
    assert CLI_HASH.isdisjoint(HISTORICAL_26_ROUTE_CLI_HASH
                               | HISTORICAL_25_ROUTE_CLI_HASH | HISTORICAL_24_ROUTE_CLI_HASH
                               | HISTORICAL_23_ROUTE_CLI_HASH | HISTORICAL_22_ROUTE_CLI_HASH
                               | HISTORICAL_38_ROUTE_CLI_HASH | HISTORICAL_39_ROUTE_CLI_HASH
                               | HISTORICAL_40_ROUTE_CLI_HASH
                               | HISTORICAL_40_ROUTE_PRE_DB_GUARD_CLI_HASH
                               | HISTORICAL_40_ROUTE_PRE_FINGERPRINT_V2_CLI_HASH
                               | HISTORICAL_40_ROUTE_PRE_EXPORT_TARGET_CLI_HASH
                               | HISTORICAL_40_ROUTE_PRE_RESCAN_RECOVERY_CLI_HASH
                               | HISTORICAL_40_ROUTE_PRE_CONTAINMENT_CLI_HASH
                               | {HISTORICAL_SEVEN_ROUTE_CLI_HASH})
    assert type(READER_HASH) is str
    assert HISTORICAL_READER_DIGEST_23 in HISTORICAL_READER_HASHES
    assert READER_HASH != HISTORICAL_READER_DIGEST_23
    assert READER_HASH not in HISTORICAL_READER_HASHES


def test_reader_comparison_argv_tripwire():
    tree = source("tests/test_experimental_staged_reader.py", source_kind="reader")
    f = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "test_cli_with_test_only_injection_matches_unmodified_json")
    assigns = [n.value for n in f.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "argvs" for t in n.targets)]
    assert len(assigns) == 1 and isinstance(assigns[0], ast.List)
    cases = []
    for row in assigns[0].elts:
        assert isinstance(row, ast.List) and len(row.elts) in (2, 3)
        assert isinstance(row.elts[1], ast.Name) and row.elts[1].id == "p"
        assert all(isinstance(x, ast.Constant) and isinstance(x.value, str) for x in [row.elts[0], *row.elts[2:]])
        cases.append((row.elts[0].value, *(x.value for x in row.elts[2:])))
    assert cases == [("validate",), ("validate", "--json"), ("validate", "--strict"), ("inspect",), ("inspect", "--json")]


def parse_without_dispatch(argv):
    from runevidence import cli
    # Historical seven-handler dispatch denial, unchanged. Only routes inside this
    # set are parsed below; any other route fails closed on ns.func is denied.
    names = ("validate", "inspect", "init", "rehash", "add", "schema", "adapters")
    saved = {name: getattr(cli, "cmd_" + name) for name in names}
    def denied(*args, **kwargs):
        raise AssertionError("parser dispatched a handler")
    try:
        for name in names:
            setattr(cli, "cmd_" + name, denied)
        ns = cli.build_parser().parse_args(argv)
        assert ns.func is denied
        return ns
    finally:
        for name, handler in saved.items():
            setattr(cli, "cmd_" + name, handler)


def test_edit_route_grammar_only():
    path = "Z:/__r14_impossible_sentinel__/manifest.json"
    rehash = parse_without_dispatch(["rehash", path, "--all", "--dry-run"])
    assert (rehash.command, rehash.path, rehash.all, rehash.targets, rehash.volatile, rehash.refresh_locators, rehash.dry_run) == ("rehash", Path(path), True, [], None, False, True)
    file = "Z:/__r14_impossible_sentinel__/file"
    add = parse_without_dispatch(["add", path, file, "--dry-run", "--no-run"])
    assert (add.command, add.path, add.files, add.dry_run, add.no_run) == ("add", Path(path), [Path(file)], True, True)


def test_read_only_route_grammar_only():
    path = "__r14_impossible_sentinel__/manifest.json"
    for route in ("validate", "inspect"):
        ns = parse_without_dispatch([route, path, "--json", "--strict", "--directory-artifacts"])
        assert (ns.command, ns.path, ns.json, ns.strict, ns.directory_artifacts) == (
            route, Path(path), True, True, True)
        ns = parse_without_dispatch([route, path])
        assert ns.directory_artifacts is False


def test_directory_flag_is_registered_only_on_read_only_routes():
    # Grammar only: inspect the parser objects; no handler is dispatched.
    import argparse

    from runevidence.cli import build_parser

    parser = build_parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert set(sub.choices) == set(ROUTES)
    for name, route in sub.choices.items():
        options = {option for action in route._actions for option in action.option_strings}
        assert ("--directory-artifacts" in options) is (name in ("validate", "validate-batch", "inspect", "assess"))


def test_comparability_route_grammar_only():
    # Grammar only: the handler is replaced before parsing, so nothing dispatches.
    from runevidence import cli

    baseline = "__r14_impossible_sentinel__/baseline.json"
    target = "__r14_impossible_sentinel__/target.json"

    def denied(*args, **kwargs):
        raise AssertionError("parser dispatched a handler")

    saved = cli.cmd_comparability
    try:
        cli.cmd_comparability = denied
        ns = cli.build_parser().parse_args([
            "comparability", baseline, target,
            "--baseline-result", "res-b", "--target-result", "res-t", "--json",
        ])
        assert ns.func is denied
        assert (ns.command, ns.baseline, ns.target, ns.baseline_result,
                ns.target_result, ns.json, ns.preflight) == (
            "comparability", Path(baseline), Path(target), "res-b", "res-t", True, False)
        # Selectors are optional in the grammar now: ordinary comparison
        # enforces both, while --preflight allows neither.
        bare = cli.build_parser().parse_args(["comparability", baseline, target])
        assert (bare.baseline_result, bare.target_result, bare.preflight) == (None, None, False)
        preflight = cli.build_parser().parse_args([
            "comparability", baseline, target, "--preflight", "--json",
        ])
        assert (preflight.preflight, preflight.json) == (True, True)
        # No strict/redaction/summary-only surface is registered for this route.
        assert not hasattr(ns, "strict")
        assert not hasattr(ns, "redact_manifest_path")
        assert not hasattr(ns, "summary_only")
        with pytest.raises(SystemExit) as caught:
            cli.build_parser().parse_args([
                "comparability", baseline, target, "--baseline-result",
            ])
        assert caught.value.code == 2
    finally:
        cli.cmd_comparability = saved


def test_migrate_route_grammar_only():
    # Grammar only: the handler is replaced before parsing, so nothing dispatches.
    # The historical seven-handler parse_without_dispatch helper does not admit
    # migrate; this uses the reviewed comparability handler-replacement pattern.
    from runevidence import cli

    path = "__r14_impossible_sentinel__/manifest.json"

    def denied(*args, **kwargs):
        raise AssertionError("parser dispatched a handler")

    saved = cli.cmd_migrate
    try:
        cli.cmd_migrate = denied
        ns = cli.build_parser().parse_args([
            "migrate", path, "--to", "0.2", "--dry-run", "--json",
        ])
        assert ns.func is denied
        assert (ns.command, ns.path, ns.to, ns.dry_run, ns.json) == (
            "migrate", Path(path), "0.2", True, True)
        # --to is validated after parse, so an unsupported value still parses.
        unsupported = cli.build_parser().parse_args(["migrate", path, "--to", "0.3"])
        assert unsupported.to == "0.3"
        # No strict/redaction/summary-only surface is registered for this route.
        assert not hasattr(ns, "strict")
        assert not hasattr(ns, "redact_manifest_path")
        assert not hasattr(ns, "summary_only")
        with pytest.raises(SystemExit) as caught:
            cli.build_parser().parse_args(["migrate", path])
        assert caught.value.code == 2
    finally:
        cli.cmd_migrate = saved


def test_directory_authoring_route_grammar_only():
    # Grammar only: add/rehash handlers are replaced before parsing.
    path = "Z:/__r14_impossible_sentinel__/manifest.json"
    directory = "Z:/__r14_impossible_sentinel__/data"
    add = parse_without_dispatch([
        "add", path, directory, "--directory", "--id", "data",
        "--kind", "dataset", "--no-run", "--dry-run",
    ])
    assert (
        add.command, add.path, add.directory, add.id, add.files, add.kind,
        add.no_run, add.dry_run,
    ) == (
        "add", Path(path), True, "data", [Path(directory)], "dataset", True, True,
    )
    rehash = parse_without_dispatch([
        "rehash", path, "id:data", "--directory", "--dry-run",
    ])
    assert rehash.command == "rehash" and rehash.directory is True
    assert rehash.targets == ["id:data"] and rehash.dry_run is True
    # Without --directory the existing file grammar is unchanged.
    add_file = parse_without_dispatch(["add", path, directory, "--id", "x"])
    assert add_file.directory is False and add_file.files == [Path(directory)]

    from runevidence import cli

    # S4-v1 is text-only and has no override flags.
    for argv in (
        ["add", path, "--directory", "--id", "data"],
        ["add", path, directory, "--directory", "--id", "data", "--json"],
        ["rehash", path, "data", "--directory", "--json"],
        ["add", path, directory, "--directory", "--id", "data", "--force"],
        ["rehash", path, "data", "--directory", "--sha256", "x"],
    ):
        with pytest.raises(SystemExit) as caught:
            cli.build_parser().parse_args(argv)
        assert caught.value.code == 2


def test_directory_authoring_flag_is_only_on_edit_routes():
    import argparse

    from runevidence.cli import build_parser

    parser = build_parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert set(sub.choices) == set(ROUTES)
    for name, route in sub.choices.items():
        options = {option for action in route._actions for option in action.option_strings}
        assert ("--directory" in options) is (name in ("add", "rehash"))


def test_conditions_route_grammar_only():
    # Grammar only: the handler is replaced before parsing, so nothing dispatches.
    # The historical seven-handler parse_without_dispatch helper does not admit
    # conditions; this uses the reviewed comparability handler-replacement pattern.
    from runevidence import cli

    path = "__r14_impossible_sentinel__/manifest.json"

    def denied(*args, **kwargs):
        raise AssertionError("parser dispatched a handler")

    saved = cli.cmd_conditions
    try:
        cli.cmd_conditions = denied
        ns = cli.build_parser().parse_args([
            "conditions", path, "--run", "run-1", "--patch", "-",
            "--clear", "environment", "--dry-run", "--json",
        ])
        assert ns.func is denied
        assert (ns.command, ns.path, ns.run, ns.patch, ns.clear, ns.dry_run, ns.json) == (
            "conditions", Path(path), "run-1", ["-"], ["environment"], True, True)
        # --patch stays a raw string: exactly "-" is stdin, "./-" is a file.
        dotted = cli.build_parser().parse_args([
            "conditions", path, "--run", "run-1", "--patch", "./-",
        ])
        assert dotted.patch == ["./-"]
        # No strict/redaction/summary-only surface and no value option exists.
        assert not hasattr(ns, "strict")
        assert not hasattr(ns, "redact_manifest_path")
        assert not hasattr(ns, "summary_only")
        assert not hasattr(ns, "set")
        assert not hasattr(ns, "value")
        with pytest.raises(SystemExit) as caught:
            cli.build_parser().parse_args(["conditions", path])
        assert caught.value.code == 2
    finally:
        cli.cmd_conditions = saved
