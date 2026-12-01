# Downloader

ENM dump + XML parsing + enrichment tool with a local web UI.

## Main Components
- `server_downloader.py`: local backend/API used by the web app.
- `web-tool/`: frontend (`index.html`, `app.js`, `styles.css`).
- `dump_multiple_enms.py`: Execute Dump workflow for multiple ENMs.
- `xml_to_txt.py`: XML parser — reads `.zip`/`.xml`/`.xml.gz` dumps (ZIPs in place, no extraction) and writes one TXT per MO.
- `post_process_4_camilo.py`, `post_process_5_tdd.py`, `post_process_6_5g.py`: enrichment steps.
- `START_DOWNLOADER.bat` / `START_DOWNLOADER_HIDDEN.vbs`: app launchers.

## Setup
1. Create and activate a Python 3 environment.
2. Install dependencies:
   - `pip install -r requirements.txt`
3. Optional (ENM client scripting wheel):
   - `pip install enm_client_scripting-1.22.2-py2.py3-none-any.whl`

## Run
- Visible mode: `START_DOWNLOADER.bat`
- Hidden mode: `START_DOWNLOADER_HIDDEN.vbs`

## Default Folders
- Site list base dir (default): `C:/Downloader/cellref`
- Parser pipeline:
  - Input: ZIP/XML files picked in the XML Parser card (**Executar: ENM Dump** uses the dump output folder)
  - Raw TXT: `C:/Dumps/todos_enms`
  - Processed MOs: `C:/Dumps/LTE_Total`
  - Reports: `C:/Camilo`

## Notes
- Runtime/generated files are ignored by Git.
- Change history is maintained in `alteracoes.md`.

## Operadora: VIVO | CLARO

O botão no cabeçalho escolhe a operadora; a página recarrega com as
configurações dela (ENMs, credenciais, pastas, escopo). A Vivo funciona como
antes. A troca é bloqueada enquanto um dump, parser ou audit estiver rodando.

Claro Puerto Rico:
- ENMs: lista própria e editável (padrão `ENMSANTURCE`, `https://renmsanturce.prt.local/`).
- Pastas: uma raiz editável no cartão **Claro folders** (padrão `C:/Claro_Reports`).
  Trocar a raiz move todas as pastas da Claro que ainda seguem a raiz antiga.
- Escopo: rede inteira (`-n *`), por região ou por município — o nome do nó
  começa com o código do município (`CAR1028_2` → `CAR*`). Cadastro em
  `bundled_scripts/claro/claro_pr_geography.json` (cópia do Portal RAN PR).
- **Executar: ENM Dump** = dump + XML/ZIP → TXT + **Process MOs** (regras da Claro, fase 3):
  grava em `C:/Claro_Reports/MOs` os mesmos arquivos do "Process MOs" do
  MoB_Claro (município, região, site, setor por letra, PLMN 330/110, alvo das
  relações e TermPoints). A pasta tem de ser diferente da dos TXT.
  Em seguida grava `Relatorios/LTE/LTE MOs` e `Relatorios/5G/5G MOs` com os mesmos
  arquivos da Vivo (`relatorios_mos_claro.py`): RetSubUnit, TermPointToMme,
  SectorCarrier, CellSleepFunction, ENodeBFunction_<sem>, DT_Info_LTE_<sem>,
  tilt_setor_LTE, EUtranCell_TDD_FDD, AddressIPv4, 5G_RET_CommonBeamforming e
  MOs_5G_W<sem>.xlsx. Os campos físicos vêm do cadastro da Claro (aba Cellrefs);
  sem cadastro, ficam em branco. NbIotCell não existe: a Claro não tem NB-IoT.
- **Cellrefs** gera o cadastro LTE e NR a partir do MANDO. Na aba **Audits**,
  **Load Balancing LTE** e **Missing GUtranFreqRelation 4G → 5G** estão disponíveis
  para Claro e Vivo, assim como **Carrier Aggregation LTE**.
- A Claro nunca usa as pastas da Vivo, e a Vivo nunca usa as da Claro
  (`operator_profiles.py`).

## Botão Executar (barra das abas)

O botão no canto direito da barra das abas executa **só o que está selecionado na
aba aberta**, e o texto dele mostra qual: **Executar: ENM Dump**, **Executar:
Cellrefs** ou **Executar: Audits** (no File Viewer ele some). Antes de começar,
uma confirmação diz o que vai rodar; na aba ENM Dump ela avisa que tudo o que está
na pasta de saída do dump é apagado antes do dump novo. Ele substituiu o antigo
**Run All**, que aparecia em todas as abas mas sempre iniciava o dump (clicado na
aba Cellrefs, apagava os dumps para recomeçar).

Durante o **ENM Dump**, o cronômetro mostra o tempo decorrido desde o início.
Cada ENM em transferência exibe o arquivo e os bytes recebidos. Quando o
servidor informa o tamanho total, aparecem também o percentual, os bytes
restantes e a estimativa de tempo restante.

## Rotina de segunda-feira

Abra `START_DOWNLOADER.bat`, configure os ENMs e o escopo e, na aba ENM Dump, clique em **Executar: ENM Dump**.
Se uma execucao falhar, clicar em **Executar: ENM Dump** novamente retoma o ultimo passo
concluido e reutiliza o dump bem-sucedido. Para iniciar uma coleta nova, marque
**Ignorar retomada e iniciar nova execucao do zero**.
Para continuar com TXT gerados por uma versao anterior, marque **Usar TXT
existentes e pular dump/parser**.
Na seção XML Parser, deixe marcada **Rotina completa dos notebooks (2 a 6)**.
Na aba **Cellrefs**, informe as pastas de downloads e deixe marcada **Incluir
geração dos cellrefs Vivo ao executar a aba ENM Dump** para encadear a geração.
O Downloader verifica as dependências e referências antes de iniciar o dump,
acrescenta à seleção os MOs usados pelos notebooks (inclusive os MOs externos
necessários aos TermPoints) e executa:

1. Extração ENM por `dump_multiple_enms.py`, usando as conexões e o escopo da interface.
2. Parser direto XML/ZIP → TXT (`xml_to_txt.py`), junto dos dumps, sem Parquet.
3. `3_Arquivos_Glob_parquet.ipynb`.
4. `4_MOs_Camilo.ipynb`, com a correção de Hotel de BTS pela célula física.
5. `5_MOs_TDD.ipynb`.
6. `6_MOs_5G.ipynb`.
7. Se selecionado, `cellref_LTE_v2.ipynb` e `CellRef_5G_v3.ipynb`.
8. Reaplicação dos passos 4 e 5 com o novo cellref, antes da publicação.

Os scripts da rotina semanal, dos cellrefs e dos audits fazem parte do
Downloader, em `bundled_scripts`, incluído no empacotamento. Os notebooks
internos não contêm resultados de execuções anteriores. A interface não solicita
pastas de código e a API usa as cópias internas, inclusive com configurações
antigas. Os arquivos originais permanecem inalterados. As referências
`cellref.xlsx` e `cellref_5g.xlsx` ficam na **pasta única das referências**, no
primeiro cartão da aba ENM Dump (Referências 4G / 5G e lista de sites), com
padrão `C:/Camilo`. O parser e a aba Cellrefs usam essa mesma seleção.
`SCIENCE.xlsx` é opcional: se ausente, os campos de site são derivados do
cellref LTE. A reaplicação física usa uma referência de sites derivada do
cellref recém-gerado, preservando o arquivo SCIENCE existente. O ambiente Python dos subprocessos precisa das
dependências de `requirements.txt`, incluindo `pyarrow`.

As opções de saída são independentes e ficam salvas no navegador:

- **Criar arquivos semanais**: grava em `C:/Camilo` os mesmos nomes com
  `_número da semana` dos notebooks. A conta continua sendo `%U + 1` (não ISO).
  Rodar novamente na mesma semana atualiza os mesmos arquivos; a numeração
  também se repete no ano seguinte, como nos notebooks. Para separar anos,
  selecione uma pasta de histórico por ano.
- **Transferir relatórios para a pasta Vivo**: grava os relatórios definidos
  pelos notebooks em `C:/Vivo Reports`, preservando `LTE/LTE MOs`, `5G/5G MOs`
  e `MoB_IMP`, incluindo `MOs_5G_W<semana>.xlsx`.

Após o processamento completo e após a geração isolada dos cellrefs, a opção
de transferência Vivo também atualiza automaticamente `cellref.xlsx`,
`cellref_5g.xlsx` e `EUtranCell_TDD_FDD.csv` em `MoB_IMP`, usando as versões
finais das pastas de referências e relatórios. Os outros arquivos exportados
pelos notebooks para `MoB_IMP` continuam sendo gravados normalmente.
O mesmo `EUtranCell_TDD_FDD.csv` também é atualizado em `LTE/LTE MOs`.

Para a Claro, use o botão **CLARO** no cabeçalho (seção "Operadora" acima):
os notebooks desta rotina implementam regras da Vivo e não rodam em dados da Claro.

Os padrões da tela e dos perfis antigos são migrados para a rotina semanal:
BARA, BARB e CTPB selecionados; CTPA desmarcado. A seleção dos ENMs fica salva
nos perfis e ao reabrir a página. As credenciais e os caminhos personalizados
são preservados; somente os caminhos antigos conhecidos são substituídos.

Sem seleção manual, **Run Parser** lê todos os ZIP/XML da pasta de entrada.
A conversão lê os ZIPs diretamente e grava os TXT brutos por MO em
`C:/Dumps/todos_enms`. Os MOs tratados seguem para `C:/Dumps/LTE_Total` e os
relatórios para `C:/Camilo`, preservando os nomes originais dos notebooks.
A limpeza completa da pasta continua acontecendo somente ao iniciar um dump.

O fluxo padrão não cria `.weekly_runs`, `.cellref_runs`, cópias dos XMLs nem
caches Parquet. O registro `downloader_manifest.json` fica junto dos dumps.
Os notebooks 3 a 6 consomem TXT por um adaptador, sem alterar os originais.
Uma falha pode deixar relatórios de etapas anteriores já atualizados, como
no processo manual; consulte o log antes de continuar.

Ao desmarcar o histórico ou a exportação Vivo, somente os relatórios necessários
aos cálculos usam uma pasta temporária do sistema, removida ao final, sem copiar
os dumps. Configurações antigas de API sem `raw_txt_dir` ainda usam o executor
anterior por compatibilidade. Não há agendamento automático.

O executor adapta diferenças de execução fora do Jupyter: remove `%%time` e
pré-visualizações, importa `numpy` explicitamente, fixa a semana durante a
execução e redireciona os caminhos para as pastas configuradas. Também trata
as variantes de maiúsculas/minúsculas dos IDs, colunas opcionais ausentes e
operações de regex incompatíveis com Arrow. Colunas com ao menos um valor
preenchido são conservadas em recortes pequenos (os notebooks usam um mínimo
de 10 ou 100). Identificadores obrigatórios ausentes geram erro; atributos opcionais
ausentes são mantidos vazios com aviso. Sem TDD no escopo, o inventário é
gerado com FDD. As relações NR sem linhas no escopo são informadas como
ignoradas. Erros que os notebooks apenas imprimiam passam a interromper o job.
Nas células de `SignalingRadioBearer` e `CarrierAggregationFunction`, o executor
salva o `df2` calculado para o MO; o original salvava o `df3` de uma célula
anterior, produzindo um relatório de outro MO. Os notebooks originais permanecem
inalterados.

O servidor aceita um fluxo por vez. Uma falha de ENM ou de notebook impede o
avanço para a etapa seguinte e não deve ser exibida como conclusão com sucesso.
Ao cancelar/desconectar, os subprocessos são encerrados quando o servidor
detecta a interrupção do stream. A cópia do dump deve ter uma pasta própria:
a verificação impede selecionar uma pasta cuja limpeza apagaria o código,
os notebooks, referências ou destinos de relatórios.

Validação local: `venv/Scripts/python.exe -m unittest discover -s tests -v`.
O build Nuitka inclui `weekly_workflow.py` e `cellref_workflow.py`; os notebooks e as referências
agora fazem parte do aplicativo; as referências continuam configuráveis. Para usar alterações no código sem
recompilar o executável, inicie por `START_DOWNLOADER.bat`.

## Audits

A aba **Audits** executa os notebooks e scripts Python cadastrados em `audit_workflow.py`,
na ordem apresentada, sem alterar os arquivos originais. Use **Verificar entradas**,
selecione os audits e clique em **Executar selecionados**. O log identifica o
notebook e a célula em execução. A seleção é validada antes do primeiro audit;
uma falha durante a execução interrompe os seguintes. Relatórios de audits já
concluídos permanecem atualizados. Cancelar encerra o subprocesso ao desconectar
o stream, mas não desfaz arquivos que o notebook já gravou.

São usados os caminhos originais em `C:/Camilo`, `C:/Dumps/LTE_Total`,
`C:/Dumps/todos_enms`, `C:/Vivo Reports` e, nos dois relatórios previstos pelo
PSCell Change, `C:/Camilao`. Não são criadas pastas `.weekly_runs` ou
`.cellref_runs` para os audits. Os audits são executados separadamente nesta aba
(**Executar selecionados** ou **Executar: Audits** no topo); a aba ENM Dump não os roda.

Ao abrir a página, **todo audit com entradas disponíveis já vem marcado**. A seleção
não fica salva no navegador: antes ficava, e audits cadastrados depois (Termpoint
LOCKED/DISABLED e IP Address) apareciam desmarcados e não rodavam.

**Load Balancing LTE** gera `LTE/LTE Mobilidade/loadBalancing.xlsx` na pasta
de relatórios da operadora (`Relatorios` dentro da raiz Claro). Usa o
`EUtranCellRelation.txt` bruto e o `EUtranCell_TDD_FDD.csv` das referências
Vivo ou da pasta `MOs` da Claro. Os TXT dos objetos externos, quando presentes
na pasta do dump, ajudam a resolver o alvo da relação. O relatório sinaliza
relações LTE com `loadBalancing = NOT_ALLOWED`. Na Vivo, as células são
comparadas pelo mesmo eNB, código de site da célula e dígito final do setor.
Na Claro, usa-se o site físico e a letra do setor, inclusive entre nós do
mesmo site.

**Missing GUtranFreqRelation 4G → 5G** segue o critério de co-site da Vivo para
as duas operadoras. Cada célula LTE FDD ou TDD desbloqueada é verificada contra
todas as frequências SSB das células NR ativas do mesmo site físico, inclusive
quando estão em outro setor ou nó. O relatório tem uma linha por célula
LTE e frequência ausente. O audit usa `GUtranFreqRelation.txt` e
`NRCellCU.txt` da pasta dos TXT brutos e o `EUtranCell_TDD_FDD.csv` das
referências Vivo ou da pasta `MOs` da Claro. Quando disponível, usa o SSB
de `NRCellDU.txt`, incluindo a frequência selecionada automaticamente.
O Excel sai em `LTE/LTE Mobilidade` na pasta de relatórios da Vivo e em
`5G/5G Mobilidade` na pasta de relatórios da Claro.

**Carrier Aggregation LTE** gera a aba **Consistency MO CA** em
`LTE/LTE Parametros/Consistency Carrier Aggregation.xlsx` para
Vivo e Claro. Selecione `CarrierAggregationFunction` e `SectorCarrier` ao
fazer o dump. Os 20 parâmetros seguem a consulta W27 da Vivo nas duas
operadoras. A verificação é por eNB. `fourLayerMimoPreferred=false` gera
desvio quando o maior `noOfTxAntennas` dos `SectorCarrier` do nó é exatamente
4. Na Claro, a coluna `UF` contém o código do município.
A aba histórica **CA Available but Deactivated** usa PM e regras de
portadoras por site, com filtro de indisponibilidade por setor.

**Sites Novos** compara os históricos existentes e atualiza também
`C:/Vivo Reports/Historico Ativação/Historico_Ativação.xlsx`. O histórico é
reconstruído uma única vez, sem acrescentar a semana atual novamente, e linhas
exatamente duplicadas são removidas. **PSCell ENDC**
precisa do MO bruto `GNBCUUPFunction` em `C:/Dumps/todos_enms`: aceita os
Parquets originais ou `GNBCUUPFunction.txt`, sem gerar Parquet intermediário.
A ausência desse MO aparece como entrada pendente. O audit de distância exige
`haversine`, incluído em `requirements.txt`.

O **PSCell Change** divide os relatórios que ultrapassam o limite de Excel
em abas numeradas, com até 1.048.575 linhas de dados por aba mais o cabeçalho.
O nome do arquivo e as colunas são preservados. A exportação grande usa escrita
sequencial para limitar o consumo de memória. O botão de execução exibe a
quantidade de audits selecionados; disponibilidade de entradas não significa
que todos estejam selecionados ou que já tenham sido executados.

Também estão cadastrados os seis audits de `C:/cellref/scripts`:
`Audit_sCellCandidate.ipynb`, `Missing_EUtranFreqRelation_4G_4G.ipynb`,
`Missing_Neighbor_4G_4G.py`, `Audit_Nearest_NRPCI.py`, `NRPCI_Planning.py` e
`Audit_NRPCI_Neighbor.py`. Selecionar Planning inclui Nearest automaticamente,
antes do planejamento, mantendo os parâmetros padrão dos scripts. O Missing
Neighbor municipal mantém o limite exclusivo de 30%. O NRPCI Neighbor em
Python e o notebook anterior usam o mesmo destino; executar ambos atualiza
esse relatório duas vezes. Os arquivos originais não são modificados.

## Geração e atualização dos cellrefs

O acesso ao portal continua manual, pois exige token. Coloque os XLSX baixados
em `C:/Cellref/LTE_dump` e `C:/Cellref/NR_dump` ou selecione outras pastas na
aba **Cellrefs**. O cabeçalho esperado fica na terceira linha. Pastas com
semanas misturadas, inclusive entre LTE e NR quando identificadas no nome, são
rejeitadas. Mantenha apenas os arquivos da execução desejada.

Os geradores integrados são LTE **v2** e 5G **v3**, incluindo suas regras
de Hotel de BTS, co-setor e azimute.
A geração necessita dos parâmetros ENM, não apenas dos arquivos do portal:
EUtranCell_TDD_FDD, GNBDUFunction, NRCellDU, NRSectorCarrier e SectorCarrier.
SectorCarrier vem da pasta dos MOs processados, independentemente da opção
de transferência Vivo. Ao executar a aba ENM Dump, os parâmetros são os recém-gerados.

Para atualizar somente os cellrefs, use **Gerar cellrefs e atualizar** na nova
aba e selecione a pasta dos relatórios ENM existentes. Deixe **Reaplicar os
passos 4 e 5** marcada para atualizar também os relatórios físicos sem repetir
o dump ou o parser XML. São usados os MOs da pasta Output Directory e os
parâmetros brutos retidos pela execução da aba ENM Dump. O escopo do inventário deve ser
compatível com os MOs. Se há TDD no inventário e faltam seus dados brutos,
a operação para e solicita uma execução completa, evitando perder as células TDD.

Os cellrefs oficiais e datados ficam nas pastas originais `C:/Cellref/LTE`
e `C:/Cellref/NR`. Os oficiais `cellref.xlsx` e `cellref_5g.xlsx` também são
atualizados na pasta única de referências. A lista de sites é reconstruída apenas dos dois arquivos oficiais;
arquivos históricos e SCIENCE não entram nessa reconstrução. A importação
manual de listas permanece como alternativa.

A aba Cellrefs também usa as pastas originais, sem `.cellref_runs`. Para reaplicar
os passos 4 e 5, os TXT brutos precisam estar disponíveis; se houver TDD no
inventário, seu TXT bruto é obrigatório. Ausência de coordenadas aparece no log.
As opções de histórico semanal e transferência Vivo continuam sendo respeitadas.

O audit PSCell Change usa as regras do PSCell do MoB Tool Box, incorporadas
ao notebook do Downloader em 09/11/2026, com `site_key_mode=cell`.
Os pares são formados pelo site físico da célula; a classificação normaliza
os setores; GUtranFreqRelation é associada por UF, eNB, célula e frequência.
Sem identificação da célula no arquivo de frequência, a execução falha.
Os três relatórios comuns incluem Distance em km, usando as coordenadas LTE
e o complemento do cellref 5G. Coordenadas ausentes deixam Distance vazio.
O audit não aplica corte de distância: no MoB esse corte pertence à geração
de comandos. Os dois relatórios adicionais do notebook continuam disponíveis.
O relatório 5G → 4G preserva também os identificadores configurados de External
e cellLocalId, sem reduzir os candidatos do MoB. Excel acima do limite é
dividido em abas; consumidores precisam ler todas as abas.
O código está embutido e não depende da instalação do MoB. Os hashes das
fontes de referência estão no manifest dos scripts.
Para repetir a comparação dos cálculos sobre os dados atuais, execute
`venv\Scripts\python.exe tests\validate_pscell_against_mob.py` na raiz do
Downloader. A validação intercepta as exportações, usa arquivos temporários e
não atualiza relatórios de produção. A serialização Excel é testada separadamente.
