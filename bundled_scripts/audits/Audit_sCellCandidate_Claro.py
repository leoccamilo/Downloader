"""Audit sCellCandidate / coverageIndicator nas relacoes LTE da Claro PR.

Mesmo conceito, abas, colunas e criterios do Audit_sCellCandidate.ipynb da Vivo:

    co-setor               sCellCandidate ALLOWED (1)              coverageIndicator OVERLAP (1)
    co-site intra-eNodeB   sCellCandidate ONLY_ALLOWED_FOR_DL (3)  coverageIndicator OVERLAP (1)
    inter-site             sCellCandidate AUTO (2)                 coverageIndicator NONE (0)

So muda a regra da rede (skill claro-rede-pr):
- alvo da relacao: o EUtranCellRelation.txt do cellref da Claro, que ja resolveu o
  alvo pelo neighborCellRef e pelos atributos do external (CGI 330110 ou nome);
- site = nome da celula ate o 1o '_' e setor = LETRA (Vivo: UF + MID(CELL, 2, 3)
  e ultimo digito). Nao existe Hotel de BTS;
- EUtranCellTDD = portadoras B41/B46/B48 (Vivo: celula iniciada por L/O);
- UF = municipio (3 letras) e Regional = regiao operacional.

    python Audit_sCellCandidate_Claro.py claro <EUtranCellRelation bruto> \
        <EUtranCellRelation do cellref> <EUtranCell_TDD_FDD.csv do cellref> <saida.xlsx>
"""
import sys

import pandas as pd

from audit_exports import write_audit_excel
import regras_claro as rc

# Valores aceitos nos formatos textual e numerico (os mesmos do notebook da Vivo).
SCELL_ALLOWED = {'ALLOWED', '1', '1 (ALLOWED)'}
SCELL_ONLY_DL = {'ONLY_ALLOWED_FOR_DL', '3', '3 (ONLY_ALLOWED_FOR_DL)'}
SCELL_AUTO = {'AUTO', '2', '2 (AUTO)'}
COVERAGE_NONE = {'0', '0 (NONE)', 'NONE'}
COVERAGE_OVERLAP = {'OVERLAP', '1', '1 (OVERLAP)'}

COLUNAS = ['Regional', 'UF', 'MUNICIPIO', 'eNB_src', 'CELL_src', 'earfcndl_src', 'Freq_tgt',
           'EUtranCellRelationId', 'sCellCandidate', 'sCellCandidate_esperado', 'coverageIndicator',
           'coverageIndicator_esperado', 'linha_comando', 'eNB_tgt', 'CELL_tgt', 'earfcndl_tgt', 'CGI']
ORDEM = ['Regional', 'UF', 'MUNICIPIO', 'eNB_src', 'CELL_src', 'eNB_tgt', 'CELL_tgt']
COLUNAS_NAO_AUDITADAS = ['UF', 'eNB', 'CELL', 'EUtranCellRelationId', 'Freq_tgt', 'CGI_alvo',
                         'sCellCandidate', 'coverageIndicator', 'linha_comando', 'Motivo']


def _texto(serie):
    return serie.fillna('').astype(str).str.strip().str.upper()


def _falha(serie, aceitos):
    return (~_texto(serie).isin(aceitos)).astype(int).astype(str)


def ler_relacoes(raw_path):
    colunas = {'eNB', 'ManagedElement', 'EUtranCell', 'ENodeBFunction', 'EUtranCellRelationId',
               'eUtranCellRelationId', 'EUtranFreqRelation', 'neighborCellRef', 'sCellCandidate',
               'coverageIndicator'}
    df = pd.read_csv(raw_path, sep='\t', encoding='latin-1', dtype='string', low_memory=False,
                     usecols=lambda c: c in colunas)
    # So as relacoes 4G->4G (as filhas de NRCellCU, 5G->4G, nao tem EUtranCell de origem).
    df = df.loc[df['ENodeBFunction'].notna() & df['EUtranCell'].notna()].copy()
    if 'ManagedElement' in df:
        df['eNB'] = df['eNB'].fillna(df['ManagedElement'])
    rel_id = pd.Series(pd.NA, index=df.index, dtype='string')
    for c in ('EUtranCellRelationId', 'eUtranCellRelationId'):
        if c in df:
            rel_id = rel_id.fillna(df[c])
    df['EUtranCellRelationId'] = rel_id
    df = df.rename(columns={'EUtranCell': 'CELL'})
    df['UF'] = rc.municipio_serie(df['eNB'])
    df['Freq_tgt'] = df['EUtranFreqRelation']
    ok = df['CELL'].notna() & df['EUtranFreqRelation'].notna() & df['EUtranCellRelationId'].notna()
    mo = df['CELL'].astype(str).map(rc.tipo_lte)
    df['linha_comando'] = (mo + '=' + df['CELL'].astype(str) + ',EUtranFreqRelation='
                           + df['EUtranFreqRelation'].astype(str) + ',EUtranCellRelation='
                           + df['EUtranCellRelationId'].astype(str)).where(ok, '')
    ref = df['neighborCellRef'].fillna('')
    df['CGI_alvo'] = ref.str.extract(r'vsDataExternalEUtranCell(?:FDD|TDD)?=([^,]+)', expand=False)
    df['_interna'] = ref.str.extract(r'vsDataEUtranCell(?:FDD|TDD)=([^,]+)', expand=False)
    return df


def run(raw_path, targets_path, cells_path, output):
    keys = ['eNB', 'CELL', 'EUtranCellRelationId', 'neighborCellRef']
    df = ler_relacoes(raw_path)
    targets = pd.read_csv(targets_path, sep='\t', encoding='latin-1', dtype='string',
                          usecols=keys + ['CELL_tgt']).dropna().drop_duplicates()
    # Alvo ambiguo (a mesma relacao com dois alvos) nunca vale.
    targets = targets.loc[~targets.duplicated(keys, keep=False)]
    df = df.merge(targets, on=keys, how='left', validate='many_to_one')

    cells = pd.read_csv(cells_path, encoding='latin-1', dtype='string',
                        usecols=['MUNICIPIO', 'eNB', 'CELL', 'CGI', 'earfcndl'])
    cells = cells.drop_duplicates('CELL')
    cells['earfcndl'] = pd.to_numeric(cells['earfcndl'], errors='coerce').astype('Int64')
    alvo = cells.rename(columns={'eNB': 'eNB_tgt', 'CELL': 'CELL_tgt', 'earfcndl': 'earfcndl_tgt'})
    df = df.merge(alvo, on='CELL_tgt', how='left')

    sem_referencia = df['CGI_alvo'].isna() & df['_interna'].isna()
    nao_resolvidas = ~sem_referencia & df['eNB_tgt'].isna()
    nao_auditadas = pd.concat([
        df.loc[nao_resolvidas].assign(Motivo='CGI da vizinha externa nao existe no EUtranCell_TDD_FDD'),
        df.loc[sem_referencia].assign(Motivo='relacao sem neighborCellRef utilizavel'),
    ], ignore_index=True).reindex(columns=COLUNAS_NAO_AUDITADAS)
    nao_auditadas = nao_auditadas.sort_values(['Motivo', 'UF', 'eNB', 'CELL'])

    a = df.loc[~sem_referencia & df['eNB_tgt'].notna()].copy()
    mesmo_site = rc.site_da_celula_serie(a['CELL'], a['eNB']).eq(
        rc.site_da_celula_serie(a['CELL_tgt'], a['eNB_tgt']))
    setor_src, setor_tgt = rc.setor_serie(a['CELL']), rc.setor_serie(a['CELL_tgt'])
    mesmo_setor = setor_src.ne('') & setor_src.eq(setor_tgt)
    a['Tipo'] = 'inter-site'
    a.loc[mesmo_site & ~mesmo_setor, 'Tipo'] = 'co-site intra-eNodeB'
    a.loc[mesmo_site & mesmo_setor, 'Tipo'] = 'co-setor'
    print(a['Tipo'].value_counts().to_string(), flush=True)

    fonte = cells[['eNB', 'CELL', 'earfcndl']].rename(
        columns={'eNB': 'eNB_src', 'CELL': 'CELL_src', 'earfcndl': 'earfcndl_src'})
    a = a.rename(columns={'eNB': 'eNB_src', 'CELL': 'CELL_src'}).merge(
        fonte, on=['eNB_src', 'CELL_src'], how='left')
    a['Regional'] = a['UF'].map(rc.regiao)

    inter = a.loc[a['Tipo'].eq('inter-site')].copy()
    inter['sCellCandidate_esperado'] = 'AUTO (2)'
    inter['coverageIndicator_esperado'] = 'NONE (0)'
    inter['Teste_sCellCandidate_inter_site'] = _falha(inter['sCellCandidate'], SCELL_AUTO)
    inter['Teste_coverageIndicator_inter_site'] = _falha(inter['coverageIndicator'], COVERAGE_NONE)
    inter = inter.loc[inter['Teste_sCellCandidate_inter_site'].eq('1')
                      | inter['Teste_coverageIndicator_inter_site'].eq('1')]

    co = a.loc[a['Tipo'].ne('inter-site')].copy()
    intra = co['Tipo'].eq('co-site intra-eNodeB')
    co['sCellCandidate_esperado'] = 'ALLOWED (1)'
    co.loc[intra, 'sCellCandidate_esperado'] = 'ONLY_ALLOWED_FOR_DL (3)'
    co['coverageIndicator_esperado'] = 'OVERLAP (1)'
    scell = _texto(co['sCellCandidate'])
    co['Teste_sCellCandidate'] = '0'
    co.loc[~intra & ~scell.isin(SCELL_ALLOWED), 'Teste_sCellCandidate'] = '1'
    co.loc[intra & ~scell.isin(SCELL_ONLY_DL), 'Teste_sCellCandidate'] = '1'
    co['Teste_coverageIndicator'] = _falha(co['coverageIndicator'], COVERAGE_OVERLAP)
    co = co.loc[co['Teste_sCellCandidate'].eq('1') | co['Teste_coverageIndicator'].eq('1')]

    co = co[COLUNAS + ['Teste_sCellCandidate', 'Teste_coverageIndicator', 'Tipo']].sort_values(ORDEM)
    inter = inter[COLUNAS + ['Teste_sCellCandidate_inter_site', 'Teste_coverageIndicator_inter_site',
                             'Tipo']].sort_values(ORDEM)
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        write_audit_excel(co, writer, sheet_name='co_site', index=False)
        write_audit_excel(inter, writer, sheet_name='inter_site', index=False)
        write_audit_excel(nao_auditadas, writer, sheet_name='nao_auditadas', index=False)
    print(f'co_site       : {len(co):,}', flush=True)
    print(f'inter_site    : {len(inter):,}', flush=True)
    print(f'nao_auditadas : {len(nao_auditadas):,}', flush=True)


if __name__ == '__main__':
    run(*sys.argv[2:])
