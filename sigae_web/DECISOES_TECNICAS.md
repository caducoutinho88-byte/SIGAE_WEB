# Relatório de decisões de estruturas de dados — SIGAE WEB

## 1. Estruturas escolhidas e justificativa

| Necessidade | Estrutura implementada | Operações principais | Complexidade esperada/pior caso |
|---|---|---|---|
| Buscar paciente ou médico por ID | Tabela hash própria com encadeamento separado e redimensionamento | Inserção, consulta e remoção por chave | O(1) esperado; O(n) no pior caso por colisões |
| Selecionar paciente prioritário | Heap binário mínimo indexado | Consultar topo O(1); inserir, remover e reclassificar O(log n) | O(log n) para alterações; O(1) para consultar o próximo |
| Listar atendimentos pela chegada | Árvore AVL própria, chave `(data/hora de chegada, ID)` | Inserção O(log n); percurso cronológico O(n) | O(log n) para inserção no pior caso, pois a AVL se mantém balanceada |
| Escolher médico elegível | Heap binário mínimo indexado de médicos disponíveis | Consultar melhor médico O(1); inserir/remover O(log m) | O(log m) para alterações; O(1) para selecionar o topo |
| Percorrer cadastro de médicos | Lista simplesmente encadeada | Inserção no final e percurso | Inserção O(1); percurso O(m) |

`n` representa a quantidade de pacientes e `m` a quantidade de médicos.

## 2. Regras de prioridade

A chave da heap de pacientes é `(nível_de_risco, chegada, ID)`. Como o nível 1 representa Emergência e o nível 5 representa Não urgente, o menor valor sai primeiro. Empates são resolvidos pela chegada mais antiga e, depois, pelo menor ID.

A heap de médicos considera `(consultas_concluídas, ordem_da_última_atribuição, ID)`. Assim, escolhe primeiro quem concluiu menos consultas; persistindo empate, quem recebeu uma atribuição há mais tempo; por último, o menor ID. A ordem de atribuição é atualizada quando o médico recebe uma chamada, mas o contador de consultas só aumenta na conclusão.

As heaps são indexadas por ID: o vetor auxiliar de posições permite atualizar a prioridade de um paciente reclassificado e remover um item específico em O(log n), sem procurar linearmente dentro da heap.

## 3. Alternativas consideradas e rejeitadas

- **Fila FIFO simples:** foi rejeitada para a triagem porque respeitaria apenas a chegada e não garantiria prioridade clínica. Para encontrar o paciente prioritário seria necessário percorrer os elementos ou ordenar a fila a cada chamada.
- **Árvore binária de busca sem balanceamento:** foi rejeitada para o histórico porque cadastros já ordenados poderiam formar uma árvore degenerada, levando inserção e busca a O(n). A AVL mantém altura O(log n) no pior caso.
- **Varredura linear de médicos a cada chamada:** seria funcional, mas custaria O(m) para escolher o médico. A heap indexada mantém o médico elegível no topo e atualiza o conjunto disponível em O(log m).
- **Estruturas prontas equivalentes (`dict`, `heapq` ou bibliotecas de árvores):** não foram usadas como implementação das estruturas centrais. As classes correspondentes estão escritas no arquivo `app.py`.

## 4. Consistência dos registros

- O paciente é armazenado uma única vez na tabela hash e na AVL de chegada.
- Somente pacientes com situação `Aguardando` permanecem na heap de triagem.
- Somente médicos com situação `Disponível` permanecem na heap de médicos elegíveis.
- A chamada retira paciente e médico das respectivas heaps na mesma operação protegida por trava (`RLock`), cria o vínculo e marca ambos como `Em atendimento`.
- A conclusão libera o médico e incrementa o contador exatamente uma vez.
- O cancelamento ou desfazimento libera o médico sem incrementar o contador. No desfazimento, o paciente volta à fila.
- Um médico ocupado não pode ser marcado como indisponível; é necessário concluir ou desfazer a chamada primeiro.

## 5. Evidências de teste

Os testes automatizados em `test_sigae.py` cobrem:

1. Pacientes cadastrados fora de ordem cronológica, com repetição de prioridades e desempate por chegada/ID.
2. Reclassificação de paciente aguardando, atualização da heap e ausência de duplicação.
3. Três médicos inicialmente empatados e distribuição das chamadas; teste também do contador após conclusão.
4. Ausência de médicos disponíveis sem remoção do paciente da fila.
5. Conclusão, cancelamento e desfazimento sem contabilizar atendimentos indevidos.
6. Bloqueio de alteração de disponibilidade durante atendimento.
7. Busca por ID e histórico cronológico.
8. Persistência e reconstrução das estruturas ao reiniciar o programa.

Execute com `python -m unittest -v test_sigae.py`.

## 6. Limitações da versão acadêmica

A aplicação não possui login, perfis de acesso, integração com sistemas externos ou controle clínico. Os dados são fictícios, armazenados em arquivo local e destinados exclusivamente à demonstração das estruturas de dados e das regras solicitadas no trabalho.
