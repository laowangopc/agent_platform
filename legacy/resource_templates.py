"""Exact native text replacement with immutable ZIP source metadata."""
import copy,hashlib,re,zipfile,xml.etree.ElementTree as ET

def fill_native_template(source,target,replacements):
 counts={i:0 for i in range(len(replacements))};modified=[];parts=[]
 with zipfile.ZipFile(source) as original,zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as output:
  for info in original.infolist():
   original_raw=original.read(info);raw=original_raw;changed=False
   if re.fullmatch(r'ppt/slides/slide\d+\.xml',info.filename):
    tree=ET.fromstring(raw)
    for node in tree.iter('{http://schemas.openxmlformats.org/drawingml/2006/main}t'):
     for index,item in enumerate(replacements):
      if node.text==item['old']:node.text=item['new'];counts[index]+=1;changed=True
    if changed:raw=ET.tostring(tree,encoding='utf-8',xml_declaration=True);modified.append(info.filename)
   # writestr updates header_offset; the source ZipInfo must remain immutable.
   output.writestr(copy.copy(info),raw)
   parts.append({'path':info.filename,'sourceSha256':hashlib.sha256(original_raw).hexdigest(),'outputSha256':hashlib.sha256(raw).hexdigest(),'modified':changed})
 if not all(counts.values()):raise ValueError('Some requested exact text was absent; original input preserved')
 return {'modifiedSlides':modified,'replacementsMatched':counts,'parts':parts,'unchangedPartsVerified':sum(not p['modified'] for p in parts)}
