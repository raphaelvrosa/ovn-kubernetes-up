// ABOUT: Pod Connectivity Analysis (Neo4j)
// ABOUT: Finds network paths between pods

MATCH (pod1:Pod)-[:MAPPED_TO]->(lsp1:LogicalSwitchPort)
      -[:ATTACHED_TO]->(ls:LogicalSwitch)
      <-[:ATTACHED_TO]-(lsp2:LogicalSwitchPort)
      <-[:MAPPED_TO]-(pod2:Pod)
WHERE pod1 <> pod2
RETURN pod1.name AS pod1,
       pod2.name AS pod2,
       ls.name AS switch,
       CASE
           WHEN pod1.namespace = pod2.namespace THEN 'same-namespace'
           ELSE 'cross-namespace'
       END AS connectivity
LIMIT 100;
