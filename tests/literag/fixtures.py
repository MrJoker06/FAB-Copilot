"""Fixed inputs for DK-01. Expected hits are maintained separately in the tests."""

TENANT = "demo-fab"
EMPLOYEES = {
    (TENANT, "MOCK001"): "EPI",
    (TENANT, "MOCK003"): "PH",
    (TENANT, "MOCK004"): "PH",
    (TENANT, "MOCK005"): "ET",
    (TENANT, "MOCK006"): "ET",
    ("other", "MOCK003"): "PH",
}

# tenant, department, reference, publication state, process, title, text, version
DOCUMENTS = (
    ("other", "PH", "KB-097", "Active", "LITHO", "异租户对准复核", "对准复核记录 PH-OTHER", "1"),
    (TENANT, "PH", "KB-098", "Draft", "LITHO", "未生效对准复核", "对准复核草稿 PH-DRAFT", "1"),
    (TENANT, "PH", "CASE-099", "Draft", "LITHO", "对准复核未验证", "未核实 PH-OPEN", "1"),
    (TENANT, "*", "KB-100", "Active", "ALL", "交班须知", "交班前登记未完事项。", "1"),
    (TENANT, "PH", "KB-101", "Active", "LITHO", "对准复核记录要求",
     "对准复核记录应包含量测时间和复核人。", "3"),
    (TENANT, "ET", "KB-102", "Active", "LITHO", "刻蚀前对准复核",
     "对准复核记录应包含转入时间及批号。", "2"),
    (TENANT, "PH", "CASE-201", "Validated", "LITHO", "对准复核交班记录",
     "本例交接时补充了缺失的量测时间。", "1"),
)
TOOL_REQUEST = {
    "query": "对准复核",
    "limit": 5,
    "process_step": "LITHO",
    "source_types": ["knowledge", "case"],
}
RETRIEVAL = {
    "raw_query": "对准复核 LITHO",
    "inferred_filters": {"process_step": "LITHO", "equipment_id": None, "defect_type": None},
    "candidate_limit": 30,
    "source_types": ["knowledge", "case"],
}
