// The classic Apache KIE editor preserves the DMN 1.2 format understood by our executor.
export const INITIAL_DMN = `<?xml version="1.0" encoding="UTF-8"?>
<dmn:definitions xmlns:dmn="http://www.omg.org/spec/DMN/20180521/MODEL/" xmlns:dmndi="http://www.omg.org/spec/DMN/20180521/DMNDI/" xmlns:di="http://www.omg.org/spec/DMN/20180521/DI/" xmlns:dc="http://www.omg.org/spec/DMN/20180521/DC/" id="definitions_review" name="资料复核" namespace="urn:uap:generic:review">
  <dmn:inputData id="input_amount" name="amount"><dmn:variable id="variable_amount" name="amount" typeRef="number"/></dmn:inputData>
  <dmn:decision id="review_level" name="复核级别">
    <dmn:variable id="variable_review" name="复核级别" typeRef="string"/>
    <dmn:informationRequirement id="requirement_amount"><dmn:requiredInput href="#input_amount"/></dmn:informationRequirement>
    <dmn:decisionTable id="table_review" hitPolicy="FIRST">
      <dmn:input id="clause_amount" label="金额"><dmn:inputExpression id="expression_amount" typeRef="number"><dmn:text>amount</dmn:text></dmn:inputExpression></dmn:input>
      <dmn:output id="output_review" name="复核级别" typeRef="string"/>
      <dmn:rule id="large_amount"><dmn:inputEntry id="large_input"><dmn:text>&gt;= 1000</dmn:text></dmn:inputEntry><dmn:outputEntry id="large_output"><dmn:text>"重点复核"</dmn:text></dmn:outputEntry></dmn:rule>
      <dmn:rule id="small_amount"><dmn:inputEntry id="small_input"><dmn:text>&lt; 1000</dmn:text></dmn:inputEntry><dmn:outputEntry id="small_output"><dmn:text>"常规复核"</dmn:text></dmn:outputEntry></dmn:rule>
    </dmn:decisionTable>
  </dmn:decision>
  <dmndi:DMNDI><dmndi:DMNDiagram id="diagram_review"><dmndi:DMNShape id="shape_amount" dmnElementRef="input_amount"><dc:Bounds x="120" y="220" width="160" height="60"/></dmndi:DMNShape><dmndi:DMNShape id="shape_review" dmnElementRef="review_level"><dc:Bounds x="400" y="210" width="180" height="80"/></dmndi:DMNShape><dmndi:DMNEdge id="edge_amount" dmnElementRef="requirement_amount"><di:waypoint x="280" y="250"/><di:waypoint x="400" y="250"/></dmndi:DMNEdge></dmndi:DMNDiagram></dmndi:DMNDI>
</dmn:definitions>`;

const namespaces = new Set([
 'http://www.omg.org/spec/DMN/20151101/dmn.xsd',
 'http://www.omg.org/spec/DMN/20180521/MODEL/',
 'https://www.omg.org/spec/DMN/20180521/MODEL/',
 'https://www.omg.org/spec/DMN/20191111/MODEL/',
 'https://www.omg.org/spec/DMN/20211108/MODEL/',
]);
const layoutNames = new Set(['ComponentsWidthsExtension','ComponentWidths','width']);
const kieLayoutNamespaces = new Set(['http://www.drools.org/kie/dmn/1.2','https://kie.org/dmn/extensions/1.0']);

/** Remove only the editor's non-executable table widths, never an unknown extension. */
export function executableDmn(xml:string):string {
 if(!xml.trim())return '';
 if(xml.length>1_000_000||/<!DOCTYPE|<!ENTITY/i.test(xml))throw new Error('模型文件过大或包含不支持的外部定义，请检查后重新导入。');
 const document=new DOMParser().parseFromString(xml,'application/xml');
 if(document.getElementsByTagName('parsererror').length||document.documentElement.localName!=='definitions')throw new Error('模型内容尚不完整，请修正后保存。');
 if(!namespaces.has(document.documentElement.namespaceURI||''))throw new Error('请选择 1.1 至 1.4 版本的决策模型。');
 for(const node of Array.from(document.getElementsByTagNameNS('*','*'))){
  if(node.localName==='import')throw new Error('请将决策保存在同一个模型文件中，暂不支持外部模型引用。');
  if(node.localName==='extensionElements'){
   const children=Array.from(node.getElementsByTagNameNS('*','*'));
   if(children.some(child=>!kieLayoutNamespaces.has(child.namespaceURI||'')||!layoutNames.has(child.localName)))throw new Error('模型包含额外执行扩展，请改用标准决策定义后保存。');
   node.parentNode?.removeChild(node);
  }
 }
 return new XMLSerializer().serializeToString(document);
}

export function modelDownload(name:string,content:string){
 const url=URL.createObjectURL(new Blob([content],{type:'application/xml;charset=utf-8'}));
 const anchor=document.createElement('a');anchor.href=url;anchor.download=name;anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
