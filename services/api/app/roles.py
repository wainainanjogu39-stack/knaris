"""Role groups used by registers and routes."""
REG = {"platform_admin", "mining_officer"}
GEO = REG | {"geologist"}
ENV = {"environment_officer", "mining_officer", "platform_admin"}
INV = {"investigator", "mining_officer"}
OPS = {"mining_officer", "company_admin"}
TRANS = {"transport_officer", "mining_officer", "company_admin"}
ASM = {"asm_officer", "mining_officer"}
FIN = {"revenue_officer", "mining_officer"}
STAFF = {"platform_admin", "mining_officer", "revenue_officer", "auditor", "security_officer", "geologist", "environment_officer", "investigator",
         "executive", "asm_officer", "transport_officer"}
ANALYST = ["platform_admin", "mining_officer", "revenue_officer", "auditor", "executive", "geologist", "environment_officer", "investigator"]
OFFICERS = ["mining_officer", "revenue_officer"]
ALL = ["*"]
NEW_ROLES = ["geologist", "environment_officer", "investigator", "executive", "asm_officer", "transport_officer"]
