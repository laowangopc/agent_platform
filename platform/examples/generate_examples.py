"""Reproducible synthetic domain packages; no engine-specific industry code."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def field(name, typ="string", required=True, ref=None):
    f = {"name": name, "label": name, "type": typ, "required": required}
    if ref:
        f["refType"] = ref
    return f

def object_type(identifier, fields):
    return {"id": identifier, "name": identifier, "fields": fields}

def seed(typ, identifier, **values):
    return {"type": typ, "id": identifier, "values": values}

def golden_tests(base, scenarios):
    """Five independent business rules, four named cases each: pass/fail/boundary/missing."""
    tests = []
    all_pass = {s[0]: "pass" for s in scenarios}
    for rule_id, key, positive, negative, boundary, missing in scenarios:
        for label, value, expected in [("normal", positive, "pass"), ("violation", negative, "fail"), ("boundary", boundary, "pass"), ("missing-evidence", missing, "unknown")]:
            inputs = dict(base)
            if label == "missing-evidence":
                inputs.pop(key, None)
            else:
                inputs[key] = value
            expected_decisions = dict(all_pass)
            expected_decisions[rule_id] = expected
            tests.append({"id": f"{rule_id}-{label}", "description": f"Synthetic business acceptance: {rule_id}, {label}", "inputs": inputs, "expectedDecisions": expected_decisions, "classification": "SYNTHETIC_GOLDEN"})
    assert len(tests) == 20
    return tests

def ontology(identifier, types, subclass_pair):
    ns = f"urn:uap:{identifier}:"
    ttl = f"@prefix ex: <{ns}> .\n@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    ttl += "\n".join(f"ex:{t['id']} a owl:Class ." for t in types) + "\n"
    ttl += f"ex:{subclass_pair[1]} a owl:Class .\nex:{subclass_pair[0]} rdfs:subClassOf ex:{subclass_pair[1]} .\n"
    for typ in types:
        for f in typ["fields"]:
            if f.get("refType"):
                ttl += f"ex:{f['name']} a owl:ObjectProperty ; rdfs:domain ex:{typ['id']} ; rdfs:range ex:{f['refType']} .\n"
            else:
                ttl += f"ex:{f['name']} a owl:DatatypeProperty .\n"
    shape = f"@prefix ex: <{ns}> .\n@prefix sh: <http://www.w3.org/ns/shacl#> .\n@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
    dtypes = {"number": "decimal", "integer": "integer", "string": "string", "boolean": "boolean", "date": "date"}
    for typ in types:
        props = []
        for f in typ["fields"]:
            restriction = f"sh:nodeKind sh:IRI ; sh:class ex:{f['refType']}" if f.get("refType") else f"sh:datatype xsd:{dtypes[f['type']]}"
            props.append(f"sh:property [ sh:path ex:{f['name']} ; {restriction} ; sh:maxCount 1 ; sh:minCount {1 if f['required'] else 0} ]")
        shape += f"ex:{typ['id']}Shape a sh:NodeShape ; sh:targetClass ex:{typ['id']} ; " + " ; ".join(props) + " .\n"
    return {"turtle": ttl, "shapes": shape}

REPORT = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{{ title }}</title><style>body{font:15px sans-serif;max-width:1000px;margin:40px auto;color:#172536}h1{color:#164b6a}table{border-collapse:collapse;width:100%}td,th{padding:10px;border:1px solid #ccd6dc}.notice{background:#fff3cf;padding:16px}.pass{color:#086443}.fail{color:#a62828}.unknown{color:#936500}</style><body><h1>{{ title }}</h1><p class="notice">合成业务示例，仅用于平台验收；不代表真实业务结论、生产资格或正式审批。</p><p>{{ result.summary }}</p><p>模型调用：{{ result.modelUsed }}；执行依据摘要：{{ evidenceDigest }}</p><h2>规则与决策</h2><table><tr><th>规则</th><th>状态</th><th>原因</th></tr>{% for d in result.decisions %}<tr><td>{{ d.name | default(d.id, true) }}</td><td class="{{ d.status }}">{{ d.status }}</td><td>{{ d.reason | default('', true) }}</td></tr>{% endfor %}</table><h2>来源对象</h2><table><tr><th>对象类型</th><th>标识</th><th>版本</th><th>证据</th></tr>{% for f in result.facts %}<tr><td>{{ f.type }}</td><td>{{ f.id }}</td><td>{{ f.revision | default('', true) }}</td><td>{{ f.citationId }}</td></tr>{% endfor %}</table><h2>验证边界</h2><ul>{% for item in result.limitations %}<li>{{ item }}</li>{% endfor %}</ul></body></html>'''

def domain(identifier, name, types, objects, rules, base, scenarios, subclass_pair):
    skill = {"id": "assess-domain", "name": "Evaluate domain rules", "description": "Query a pinned data snapshot and execute configured domain decisions; synthetic example", "inputSchema": {"type": "object", "properties": {k: {"type": ["boolean" if isinstance(v, bool) else "number" if isinstance(v, (int, float)) else "string", "null"]} for k,v in base.items()}}, "outputSchema": {"type": "object", "properties": {"decisions": {"type": "array"}}}, "toolIds": []}
    return {"id": identifier, "version": "1.0.0", "name": name, "description": "SYNTHETIC_EXAMPLE: independent configurable domain package, not production/bank acceptance", "classification": "SYNTHETIC_EXAMPLE", "ontology": ontology(identifier, types, subclass_pair), "objectTypes": types, "seedObjects": objects, "rules": [{"id": rid, "name": title, "expression": expression, "inputs": {}} for rid,title,expression in rules], "skills": [skill], "agents": [{"id": "domain-analyst", "name": "Domain analyst", "instructions": "Use the pinned package and data snapshot. Keep source facts, deterministic rule results and model narrative separate. Missing evidence is unknown. Never issue unsupported business approval.", "skillIds": ["assess-domain"]}], "actions": [], "workflows": [{"id": "assessment", "name": "Rule assessment", "nodes": [{"id": "start", "type": "start", "next": [rules[0][0]]}] + [{"id": r[0], "type": "rule", "ruleId": r[0], "next": [rules[i+1][0] if i+1 < len(rules) else "end"]} for i,r in enumerate(rules)] + [{"id": "end", "type": "end", "next": []}]}], "pages": [{"id": t["id"].lower()+"-list", "name": t["name"]+" list", "kind": "list", "objectType": t["id"]} for t in types] + [{"id": "relations", "name": "Relations", "kind": "graph", "objectType": types[0]["id"]}, {"id": "report", "name": "Evidence report", "kind": "report", "objectType": types[0]["id"]}], "report": {"title": name + " · 合成数据执行报告", "template": REPORT}, "tests": golden_tests(base, scenarios), "exampleRun": {"agentId": "domain-analyst", "prompt": "评估本领域合成数据，列出确定性规则结果、缺失证据与来源，生成报告。", "inputs": base, "mode": "deterministic"}}

finance_types = [object_type("Enterprise", [field("enterpriseName"), field("enterpriseActive","boolean")]), object_type("Loan", [field("borrower",ref="Enterprise"),field("principal","number"),field("loanCurrency"),field("overdueDays","integer")]), object_type("Guarantee", [field("guaranteedLoan",ref="Loan"),field("guaranteedAmount","number"),field("guaranteeCurrency")]), object_type("Exposure", [field("exposureEnterprise",ref="Enterprise"),field("totalExposure","number"),field("creditLimit","number")])]
finance_base={"totalExposure":800000,"creditLimit":1000000,"guaranteedAmount":900000,"requiredGuarantee":800000,"overdueDays":0,"enterpriseActive":True,"loanCurrency":"CNY","guaranteeCurrency":"CNY"}
finance_rules=[("exposure-limit","敞口不超过授信限额","if totalExposure = null or creditLimit = null then null else totalExposure <= creditLimit"),("guarantee-coverage","担保金额覆盖要求","if guaranteedAmount = null or requiredGuarantee = null then null else guaranteedAmount >= requiredGuarantee"),("overdue-policy","逾期天数政策","if overdueDays = null then null else overdueDays <= 30"),("enterprise-active","企业状态有效","if enterpriseActive = null then null else enterpriseActive = true"),("currency-match","贷款与担保币种一致","if loanCurrency = null or guaranteeCurrency = null then null else loanCurrency = guaranteeCurrency")]
finance=domain("finance","金融业务包",finance_types,[seed("Enterprise","enterprise-001",enterpriseName="合成企业一",enterpriseActive=True),seed("Loan","loan-001",borrower="enterprise-001",principal=800000,loanCurrency="CNY",overdueDays=0),seed("Guarantee","guarantee-001",guaranteedLoan="loan-001",guaranteedAmount=900000,guaranteeCurrency="CNY"),seed("Exposure","exposure-001",exposureEnterprise="enterprise-001",totalExposure=800000,creditLimit=1000000)],finance_rules,finance_base,[("exposure-limit","totalExposure",800000,1000001,1000000,None),("guarantee-coverage","guaranteedAmount",900000,799999,800000,None),("overdue-policy","overdueDays",0,31,30,None),("enterprise-active","enterpriseActive",True,False,True,None),("currency-match","guaranteeCurrency","CNY","USD","CNY",None)],("Enterprise","BusinessEntity"))
finance["inputBindings"]=[
    {"name":"totalExposure","expression":'if count(objects[type = "Loan"]) = 0 then null else sum(objects[type = "Loan"].values.principal)'},
    {"name":"creditLimit","expression":'if count(objects[type = "Exposure"]) = 0 then null else sum(objects[type = "Exposure"].values.creditLimit)'},
    {"name":"guaranteedAmount","expression":'if count(objects[type = "Guarantee"]) = 0 then null else sum(objects[type = "Guarantee"].values.guaranteedAmount)'},
    {"name":"requiredGuarantee","expression":'totalExposure'},
    {"name":"overdueDays","expression":'if count(objects[type = "Loan"]) = 0 then null else max(objects[type = "Loan"].values.overdueDays)'},
    {"name":"enterpriseActive","expression":'if count(objects[type = "Enterprise"]) = 0 then null else every e in objects[type = "Enterprise"] satisfies e.values.enterpriseActive = true'},
    {"name":"loanCurrency","expression":'if count(objects[type = "Loan"]) = 0 then null else objects[type = "Loan"][1].values.loanCurrency'},
    {"name":"guaranteeCurrency","expression":'if count(objects[type = "Guarantee"]) = 0 then null else objects[type = "Guarantee"][1].values.guaranteeCurrency'},
]

manufacturing_types=[object_type("Order",[field("orderNumber"),field("orderedMaterial",ref="Material"),field("requiredQuantity","integer")]),object_type("Material",[field("materialName"),field("materialQualified","boolean")]),object_type("Inventory",[field("stockMaterial",ref="Material"),field("availableQuantity","integer")]),object_type("Equipment",[field("equipmentName"),field("equipmentAvailable","boolean"),field("remainingCapacity","number")]),object_type("AdjustmentWorkOrder",[field("adjustedOrder",ref="Order"),field("assignedEquipment",ref="Equipment"),field("requestedQuantity","integer"),field("adjustmentAuthorized","boolean")])]
manufacturing_base={"availableQuantity":120,"requiredQuantity":100,"materialQualified":True,"equipmentAvailable":True,"remainingCapacity":120,"requiredCapacity":100,"adjustmentAuthorized":True}
manufacturing_rules=[("inventory-cover","库存满足订单","if availableQuantity = null or requiredQuantity = null then null else availableQuantity >= requiredQuantity"),("material-qualified","物料质量有效","if materialQualified = null then null else materialQualified = true"),("equipment-ready","设备可用","if equipmentAvailable = null then null else equipmentAvailable = true"),("capacity-cover","产能满足需求","if remainingCapacity = null or requiredCapacity = null then null else remainingCapacity >= requiredCapacity"),("adjustment-authorized","调整工单已授权","if adjustmentAuthorized = null then null else adjustmentAuthorized = true")]
manufacturing=domain("manufacturing","制造业务包",manufacturing_types,[seed("Material","material-001",materialName="合成钢材",materialQualified=True),seed("Order","order-001",orderNumber="SYN-ORDER-001",orderedMaterial="material-001",requiredQuantity=100),seed("Inventory","stock-001",stockMaterial="material-001",availableQuantity=120),seed("Equipment","equipment-001",equipmentName="合成设备一",equipmentAvailable=True,remainingCapacity=120),seed("AdjustmentWorkOrder","adjustment-001",adjustedOrder="order-001",assignedEquipment="equipment-001",requestedQuantity=100,adjustmentAuthorized=True)],manufacturing_rules,manufacturing_base,[("inventory-cover","availableQuantity",120,99,100,None),("material-qualified","materialQualified",True,False,True,None),("equipment-ready","equipmentAvailable",True,False,True,None),("capacity-cover","remainingCapacity",120,99,100,None),("adjustment-authorized","adjustmentAuthorized",True,False,True,None)],("Equipment","Asset"))
manufacturing["actions"]=[]  # Real writes are supplied by optional/manufacturing-write.patch.json after connection configuration.
manufacturing["inputBindings"]=[
    {"name":"availableQuantity","expression":'if count(objects[type = "Inventory"]) = 0 then null else sum(objects[type = "Inventory"].values.availableQuantity)'},
    {"name":"requiredQuantity","expression":'if count(objects[type = "Order"]) = 0 then null else sum(objects[type = "Order"].values.requiredQuantity)'},
    {"name":"materialQualified","expression":'if count(objects[type = "Material"]) = 0 then null else every m in objects[type = "Material"] satisfies m.values.materialQualified = true'},
    {"name":"equipmentAvailable","expression":'if count(objects[type = "Equipment"]) = 0 then null else every e in objects[type = "Equipment"] satisfies e.values.equipmentAvailable = true'},
    {"name":"remainingCapacity","expression":'if count(objects[type = "Equipment"]) = 0 then null else sum(objects[type = "Equipment"].values.remainingCapacity)'},
    {"name":"requiredCapacity","expression":'requiredQuantity'},
    {"name":"adjustmentAuthorized","expression":'if count(objects[type = "AdjustmentWorkOrder"]) = 0 then null else every a in objects[type = "AdjustmentWorkOrder"] satisfies a.values.adjustmentAuthorized = true'},
    {"name":"materialShortfall","expression":'if requiredQuantity = null or availableQuantity = null then null else max([0, requiredQuantity - availableQuantity])'},
]

hr_types=[object_type("Position",[field("positionName"),field("requiredSkill",ref="Skill"),field("minimumExperience","number")]),object_type("Person",[field("personName"),field("assignedPosition",ref="Position"),field("possessedSkill",ref="Skill"),field("experienceYears","number"),field("employeeActive","boolean")]),object_type("Skill",[field("skillName"),field("skillLevel","integer")]),object_type("Qualification",[field("qualifiedPerson",ref="Person"),field("qualificationName"),field("qualificationCurrent","boolean")])]
hr_base={"experienceYears":5,"minimumExperience":3,"skillLevel":4,"requiredSkillLevel":3,"qualificationCurrent":True,"employeeActive":True,"allocationPercent":80}
hr_rules=[("experience-match","工作经验满足岗位","if experienceYears = null or minimumExperience = null then null else experienceYears >= minimumExperience"),("skill-level","技能等级满足岗位","if skillLevel = null or requiredSkillLevel = null then null else skillLevel >= requiredSkillLevel"),("qualification-current","资格有效","if qualificationCurrent = null then null else qualificationCurrent = true"),("person-active","人员在岗有效","if employeeActive = null then null else employeeActive = true"),("allocation-cap","人员分配未超载","if allocationPercent = null then null else allocationPercent <= 100")]
hr=domain("human-resources","人力业务包",hr_types,[seed("Skill","skill-001",skillName="合成质量检验技能",skillLevel=4),seed("Position","position-001",positionName="合成检验岗位",requiredSkill="skill-001",minimumExperience=3),seed("Person","person-001",personName="合成人员一",assignedPosition="position-001",possessedSkill="skill-001",experienceYears=5,employeeActive=True),seed("Qualification","qualification-001",qualifiedPerson="person-001",qualificationName="合成资格证书",qualificationCurrent=True)],hr_rules,hr_base,[("experience-match","experienceYears",5,2,3,None),("skill-level","skillLevel",4,2,3,None),("qualification-current","qualificationCurrent",True,False,True,None),("person-active","employeeActive",True,False,True,None),("allocation-cap","allocationPercent",80,101,100,None)],("Person","Agent"))
hr_types[0]["fields"].append(field("requiredSkillLevel","integer"))
hr_types[1]["fields"].append(field("allocationPercent","number"))
hr["seedObjects"][1]["values"]["requiredSkillLevel"]=3
hr["seedObjects"][2]["values"]["allocationPercent"]=80
hr["ontology"]=ontology("human-resources",hr_types,("Person","Agent"))
hr["inputBindings"]=[
    {"name":"experienceYears","expression":'if count(objects[type = "Person"]) = 0 then null else min(objects[type = "Person"].values.experienceYears)'},
    {"name":"minimumExperience","expression":'if count(objects[type = "Position"]) = 0 then null else max(objects[type = "Position"].values.minimumExperience)'},
    {"name":"skillLevel","expression":'if count(objects[type = "Skill"]) = 0 then null else min(objects[type = "Skill"].values.skillLevel)'},
    {"name":"requiredSkillLevel","expression":'if count(objects[type = "Position"]) = 0 then null else max(objects[type = "Position"].values.requiredSkillLevel)'},
    {"name":"qualificationCurrent","expression":'if count(objects[type = "Qualification"]) = 0 then null else every q in objects[type = "Qualification"] satisfies q.values.qualificationCurrent = true'},
    {"name":"employeeActive","expression":'if count(objects[type = "Person"]) = 0 then null else every p in objects[type = "Person"] satisfies p.values.employeeActive = true'},
    {"name":"allocationPercent","expression":'if count(objects[type = "Person"]) = 0 then null else max(objects[type = "Person"].values.allocationPercent)'},
    {"name":"skillGap","expression":'if requiredSkillLevel = null or skillLevel = null then null else max([0, requiredSkillLevel - skillLevel])'},
]

def main():
    files=[]
    for package in [finance,manufacturing,hr]:
        path=ROOT / (package["id"]+".json")
        raw=(json.dumps(package,ensure_ascii=False,indent=2)+"\n").encode("utf-8")
        path.write_bytes(raw)
        files.append({"path":path.name,"sha256":hashlib.sha256(raw).hexdigest(),"bytes":len(raw),"domain":package["id"],"version":package["version"],"classification":"SYNTHETIC_EXAMPLE","goldenCases":len(package["tests"]),"objects":len(package["seedObjects"]),"source":"generate_examples.py; no third-party data"})
    failures={"classification":"SYNTHETIC_NEGATIVE_CASES","cases":[{"id":"invalid-reference","description":"Package agent refers to an absent skill; import must return 400"},{"id":"missing-required-object-field","description":"Object lacks declared required field; mutation must return 400"},{"id":"stale-object-revision","description":"Concurrent update with stale expectedVersion must return 409"},{"id":"cross-tenant-read","description":"Other tenant cannot read package, snapshot, run or artifact"},{"id":"inconsistent-ontology","description":"Inconsistent snapshot must remain INVALID and cannot create a completed run"},{"id":"missing-model-route","description":"model mode without configured model fails and creates no report"},{"id":"approval-required","description":"Human or action requiresApproval policy blocks execution until recorded approval"},{"id":"external-action-not-configured","description":"Absent action adapter must be NOT_RUN or explicit failure, never action success"},{"id":"external-sparql-service","description":"SPARQL SERVICE and mutation are denied"},{"id":"missing-decision-input","description":"Missing FEEL input returns unknown, never pass"}]}
    (ROOT/"negative-cases.json").write_text(json.dumps(failures,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (ROOT/"manifest.json").write_text(json.dumps({"schemaVersion":"1.0","classification":"SYNTHETIC_EXAMPLE","generator":"generate_examples.py","files":files,"totalGoldenCases":60},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"generated":files,"totalGoldenCases":60},ensure_ascii=False))

if __name__=="__main__":
    main()
