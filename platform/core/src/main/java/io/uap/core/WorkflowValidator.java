package io.uap.core;
import static io.uap.core.Json.*;
import java.util.*;
/** Deployment-time graph integrity and termination constraints. */
final class WorkflowValidator {
 private WorkflowValidator(){}
 static void validate(Map<String,Object> workflow,Map<String,Set<String>> indexes){
  if(workflow.containsKey("maxNodeExecutions")){Object value=workflow.get("maxNodeExecutions");if(!(value instanceof Number n)||n.doubleValue()!=n.intValue()||n.intValue()<1||n.intValue()>2000)throw ApiException.bad("maxNodeExecutions must be 1..2000");}var list=Json.list(workflow.get("nodes"));if(list.isEmpty()||list.size()>1000)throw ApiException.bad("Workflow requires 1..1000 nodes");
  var nodes=new LinkedHashMap<String,Map<String,Object>>();String start=null;
  for(var node:list){String key=id(required(node,"id"));if(nodes.put(key,node)!=null)throw ApiException.bad("Duplicate workflow node");String kind=required(node,"type");if(kind.equals("start")){if(start!=null)throw ApiException.bad("Workflow requires exactly one start node");start=key;}
   if(!Set.of("start","rule","skill","agent","action","human","condition","parallel","wait","batch","end").contains(kind))throw ApiException.bad("Unsupported workflow node type");
   if(Set.of("rule","skill","agent","action").contains(kind)&&!indexes.get(kind+"s").contains(str(node,kind+"Id")))throw ApiException.bad("Workflow references unknown "+kind);
   if(kind.equals("wait")){Object wait=node.getOrDefault("durationSeconds",node.get("seconds"));if(!(wait instanceof Number n)||n.doubleValue()<0||n.doubleValue()>604800)throw ApiException.bad("Wait durationSeconds must be 0..604800");}
   if(kind.equals("condition")){required(node,"expression");required(node,"onTrue");required(node,"onFalse");}if(kind.equals("parallel")){var branches=PlatformService.array(node.get("branches"));if(branches.isEmpty()||branches.size()>16)throw ApiException.bad("Parallel requires 1..16 branches");required(node,"join");}if(kind.equals("batch")){required(node,"body");required(node,"join");Object batch=node.get("maxItems");if(!(batch instanceof Number n)||n.doubleValue()!=n.intValue()||n.intValue()<1||n.intValue()>10000)throw ApiException.bad("Batch maxItems must be 1..10000");}
  }
  if(start==null)throw ApiException.bad("Workflow requires exactly one start node");
  var edges=new HashMap<String,List<String>>();var reverse=new HashMap<String,List<String>>();var ends=new HashSet<String>();
  for(var entry:nodes.entrySet()){var node=entry.getValue();String kind=str(node,"type");if(!Set.of("end","condition","parallel").contains(kind)&&PlatformService.array(node.get("next")).size()!=1)throw ApiException.bad("Sequential workflow nodes require exactly one next edge");var targets=new LinkedHashSet<String>();for(Object target:PlatformService.array(node.get("next")))targets.add(target.toString());
   for(String k:List.of("onTrue","onFalse","onTimeout","onError","body","join")){String ref=str(node,k);if(!ref.isBlank())targets.add(ref);}
   for(Object branch:PlatformService.array(node.get("branches"))){if(branch instanceof Map<?,?> m){String ref=str(Json.map(m),"target");if(!ref.isBlank())targets.add(ref);}else targets.add(branch.toString());}
   for(String target:targets){if(!nodes.containsKey(target))throw ApiException.bad("Workflow edge references unknown node");reverse.computeIfAbsent(target,k->new ArrayList<>()).add(entry.getKey());}
   if(str(node,"type").equals("end")){if(!targets.isEmpty())throw ApiException.bad("End nodes cannot have outgoing edges");ends.add(entry.getKey());}else if(targets.isEmpty())throw ApiException.bad("Non-end workflow node has no continuation");
   if(str(node,"type").equals("condition")&&targets.size()<2)throw ApiException.bad("Condition node requires at least two branches");
   edges.put(entry.getKey(),new ArrayList<>(targets));
  }
  if(ends.isEmpty())throw ApiException.bad("Workflow requires an end node");
  var reachable=walk(Set.of(start),edges);if(reachable.size()!=nodes.size())throw ApiException.bad("Workflow contains unreachable nodes");
  var terminating=walk(ends,reverse);if(terminating.size()!=nodes.size())throw ApiException.bad("Every workflow node must reach an end node");
  // Removing explicitly bounded nodes must leave an acyclic graph: every cycle
  // then crosses a node whose runtime iteration budget is declared and finite.
  var unbounded=new HashSet<>(nodes.keySet());for(var entry:nodes.entrySet())if(entry.getValue().containsKey("maxIterations")){Object raw=entry.getValue().get("maxIterations");if(!(raw instanceof Number n)||n.intValue()<1||n.intValue()>1000||n.doubleValue()!=n.intValue())throw ApiException.bad("maxIterations must be an integer in 1..1000");unbounded.remove(entry.getKey());}
  var visiting=new HashSet<String>();var visited=new HashSet<String>();for(String key:unbounded)if(cyclic(key,edges,unbounded,visiting,visited))throw ApiException.bad("Workflow has a cycle without a bounded maxIterations node");
 }
 static Set<String> walk(Set<String> start,Map<String,List<String>> edges){var seen=new HashSet<String>();var queue=new ArrayDeque<>(start);while(!queue.isEmpty()){String node=queue.removeFirst();if(seen.add(node))queue.addAll(edges.getOrDefault(node,List.of()));}return seen;}
 static boolean cyclic(String key,Map<String,List<String>> edges,Set<String> allowed,Set<String> visiting,Set<String> visited){if(visiting.contains(key))return true;if(visited.contains(key))return false;visiting.add(key);for(String next:edges.getOrDefault(key,List.of()))if(allowed.contains(next)&&cyclic(next,edges,allowed,visiting,visited))return true;visiting.remove(key);visited.add(key);return false;}
}
