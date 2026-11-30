# -*- coding: utf-8 -*-
"""Cadastro da Claro PR — o equivalente ao MOs_One_Drive da Vivo.

Junta as duas fontes e grava os arquivos que o resto do Tool Box le da pasta de
cadastro (`onedrive_dir`), com as MESMAS colunas do cadastro da Vivo:

    rede inteira (TXT por MO, saida do conversor_xml)   -> parametros de REDE
    MANDO (mando_cells_<data>.csv, o "cellref" da Claro) -> parametros FISICOS

Saidas:
    EUtranCell_TDD_FDD.csv / .txt   celulas 4G, rede + coordenada/azimute/altura
    cellref_5g.xlsx                 celulas 5G, idem
    EUtranCellRelation.txt          relacoes 4G->4G da rede inteira (lista de
                                    sites e vizinhas dinamicas), com o alvo resolvido
    5G_NRCellDU.txt, Slot.txt       rede inteira, para a lista de sites
    cadastro_resumo.json            numeros da geracao

Campos FISICOS — so o que o MANDO tem, como o cellref da Vivo so usa o science:

    coordenada  MANDO, posicao do SITE (L_Latitude/L_Longitude)
    azimute     1) MANDO, a propria celula (A_Azimuth_TN)
                2) MANDO, outra celula do mesmo site+setor (mesma tecnologia antes),
                   pela MODA do setor (a mesma regra do cellref_LTE_v2 da Vivo)
    tilts, altura, beamwidth, antena, MIMO: a propria celula; senao a irma do setor

Celula que o MANDO nao tem (nem uma irma do mesmo setor) fica EM BRANCO, como na
Vivo: nada de estimar azimute pelas vizinhas, padrao pela letra ou coordenada do
ENM (removidos em 30/11/2026 a pedido do usuario — dado inventado no cadastro).
A coordenada da ANTENA do MANDO (A_*) nao e usada: em ~50 celulas ela esta
claramente errada (ex.: FAJ1414 com a latitude copiada na longitude).

Origem: `mob_toolbox/app/cadastro_claro.py` do MoB_Claro (commit b9a443e), rodada
pelo Downloader como subprocesso (aba Cellrefs, modo Claro). O Downloader nao
importa o MoB. Mudancas: import local (`regras_claro`), TXT em latin-1, linha de
comando no fim (pasta do MANDO, trava contra pastas da Vivo) e, desde 30/11/2026,
sem os campos inventados acima, sem as colunas Coord_Fonte/Azimute_Fonte/Alerta,
sem cadastro_alertas.xlsx e sem AddressIPv4_X2.txt (ninguem no Downloader le).

    python cadastro_claro.py <pasta_txt_rede> <mando.csv | pasta do MANDO> <pasta_cadastro>
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import pandas as pd

import regras_claro as rc

# Encoding dos TXT do xml_to_txt.py (o dump da Claro e todo ASCII, mas e o contrato).
_ENCODING_TXT = 'latin-1'

PES_PARA_METROS = 0.3048
# O cellref da Vivo grava Beamwidth = 65 em todas as celulas; aqui so quando o
# MANDO nao tem a largura do feixe.
BEAMWIDTH_PADRAO = 65.0

COLUNAS_LTE = [
    'Regional', 'UF', 'CN', 'MUNICIPIO', 'BAIRRO', 'Site_Name', 'ENDERECO', 'eNB', 'eNBId',
    'CELL', 'cellId', 'earfcndl', 'dlChannelBandwidth', 'tac', 'PCI', 'physicalLayerCellIdGroup',
    'physicalLayerSubCellId', 'rachRootSequence', 'catm1SupportEnabled', 'CGI', 'crsGain',
    'cellRange', 'primaryPlmnReserved', 'primaryUpperLayerInd', 'Latitude', 'Longitude',
    'Azimute', 'Altura', 'administrativeState', 'operationalState', 'SiteType', 'Tipo',
    # --- so na Claro ---
    'Site', 'Setor', 'Portadora', 'Banda', 'Radio', 'Beamwidth', 'MechanicalTilt',
    'ElectricalTilt', 'MIMO', 'AntennaType', 'Classe', 'Cluster', 'Morfologia',
]

COLUNAS_NR = [
    'REGION', 'UF', 'MARKET', 'CN', 'MUNICIPIO', 'BAIRRO', 'ENDERECO', 'SiteID', 'Site_Name',
    'Cellname', 'GNodeBID', 'Longitude', 'Latitude', 'SectorID', 'Cellname.1',
    'administrativeState', 'cellState', 'NCI', 'DL_NR_ARFCN', 'NR_PCI', 'MCC', 'MNC',
    'NR_TrackingAreaCode', 'Azimuth', 'Beamwidth', 'MechanicalTilt', 'ElectricalTilt',
    'AntennaType', 'Vendor', 'Band', 'SiteType', 'EPRE', 'CableLossDL', 'Height',
    'Technology_Name', 'Category_Name',
    # --- so na Claro ---
    'Site', 'Setor', 'Portadora', 'Radio', 'MIMO', 'Classe', 'Cluster', 'Morfologia',
    'operationalState', 'cellLocalId', 'CGI',
]


# ---------------------------------------------------------------------------
# Leitura da rede (TXT por MO do conversor)
# ---------------------------------------------------------------------------

def _ler(pasta: Path, mo: str, colunas: Optional[set] = None) -> pd.DataFrame:
    arq = Path(pasta) / f"{mo}.txt"
    if not arq.exists():
        raise FileNotFoundError(f"{arq} not found — run the XML converter first")
    usecols = (lambda c: c in colunas) if colunas else None
    return pd.read_csv(arq, sep="\t", dtype=str, low_memory=False, usecols=usecols,
                       encoding=_ENCODING_TXT)


def _coalesce(df: pd.DataFrame, *nomes: str) -> pd.Series:
    """Primeira coluna preenchida entre aliases (ERBS usa `EUtranCellFDDId`, RadioNode `eUtranCellFDDId`)."""
    out = pd.Series(np.nan, index=df.index, dtype=object)
    for n in nomes:
        if n in df.columns:
            out = out.fillna(df[n])
    return out


def _rede_lte(pasta: Path) -> pd.DataFrame:
    comuns = {'eNB', 'cellId', 'tac', 'physicalLayerCellIdGroup', 'physicalLayerSubCellId',
              'rachRootSequence', 'crsGain', 'cellRange', 'primaryPlmnReserved',
              'primaryUpperLayerInd', 'administrativeState', 'operationalState'}
    fdd = _ler(pasta, "EUtranCellFDD", comuns | {'EUtranCellFDDId', 'eUtranCellFDDId',
                                                  'earfcndl', 'dlChannelBandwidth'})
    fdd['CELL'] = _coalesce(fdd, 'eUtranCellFDDId', 'EUtranCellFDDId')
    fdd['Tipo'] = 'FDD'
    tdd = _ler(pasta, "EUtranCellTDD", comuns | {'EUtranCellTDDId', 'eUtranCellTDDId',
                                                  'earfcn', 'channelBandwidth'})
    tdd['CELL'] = _coalesce(tdd, 'eUtranCellTDDId', 'EUtranCellTDDId')
    tdd = tdd.rename(columns={'earfcn': 'earfcndl', 'channelBandwidth': 'dlChannelBandwidth'})
    tdd['Tipo'] = 'TDD'
    lte = pd.concat([fdd, tdd], ignore_index=True)
    lte = lte.dropna(subset=['CELL']).drop_duplicates(subset=['eNB', 'CELL'])

    enb = _ler(pasta, "ENodeBFunction", {'eNB', 'eNBId', 'eNodeBPlmnId_mcc', 'eNodeBPlmnId_mnc'})
    enb = enb.drop_duplicates(subset=['eNB'])
    lte = lte.merge(enb, on='eNB', how='left')

    grupo = pd.to_numeric(lte['physicalLayerCellIdGroup'], errors='coerce')
    sub = pd.to_numeric(lte['physicalLayerSubCellId'], errors='coerce')
    lte['PCI'] = (grupo * 3 + sub).astype('Int64')
    mcc = lte['eNodeBPlmnId_mcc'].fillna(rc.MCC)
    mnc = lte['eNodeBPlmnId_mnc'].fillna(rc.MNC)
    ok = lte['eNBId'].notna() & lte['cellId'].notna()
    lte['CGI'] = np.where(ok, mcc + mnc + '-' + lte['eNBId'].astype(str) + '-' + lte['cellId'].astype(str), '')
    return lte


def _rede_nr(pasta: Path) -> pd.DataFrame:
    cu = _ler(pasta, "NRCellCU", {'eNB', 'nRCellCUId', 'cellLocalId', 'nCI', 'nRTAC',
                                  'cellState', 'serviceState', 'nRFrequencyRef'})
    du = _ler(pasta, "NRCellDU", {'eNB', 'nRCellDUId', 'nRPCI', 'ssbFrequency',
                                  'ssbFrequencyAutoSelected', 'bandList', 'bandListManual',
                                  'ssbSubCarrierSpacing', 'administrativeState',
                                  'operationalState', 'nRTAC'})
    gnb = _ler(pasta, "GNBCUCPFunction", {'eNB', 'gNBId', 'gNBIdLength', 'pLMNId_mcc', 'pLMNId_mnc'})
    cu = cu.dropna(subset=['nRCellCUId']).drop_duplicates(subset=['eNB', 'nRCellCUId'])
    du = du.dropna(subset=['nRCellDUId']).drop_duplicates(subset=['eNB', 'nRCellDUId'])
    du = du.rename(columns={'nRCellDUId': 'nRCellCUId', 'nRTAC': 'nRTAC_du'})
    nr = cu.merge(du, on=['eNB', 'nRCellCUId'], how='outer')
    nr = nr.merge(gnb.drop_duplicates(subset=['eNB']), on='eNB', how='left')
    nr['nRTAC'] = nr['nRTAC'].fillna(nr['nRTAC_du'])
    # ssbFrequency = 0 quer dizer "escolhida pelo no": o valor real fica no AutoSelected.
    ssb = pd.to_numeric(nr['ssbFrequency'], errors='coerce')
    auto = pd.to_numeric(nr['ssbFrequencyAutoSelected'], errors='coerce')
    nr['ssb_real'] = ssb.where(ssb > 0, auto).astype('Int64')
    return nr


def _relacoes_lte(pasta: Path, lte: pd.DataFrame) -> pd.DataFrame:
    """EUtranCellRelation 4G->4G da rede inteira, com a celula alvo resolvida.

    O alvo sai do `neighborCellRef` (a autoridade, mesma regra da Vivo):
    interna -> `...,vsDataEUtranCellFDD=<celula>`; externa -> o id do
    ExternalEUtranCell, que na Claro e `330110-<eNBId>-<cellId>` (ANR) ou o
    proprio nome da celula. Relacoes de NRCellCU (5G->4G) ficam de fora: nao
    tem EUtranCell de origem.
    """
    rel = _ler(pasta, "EUtranCellRelation", {'eNB', 'EUtranCell', 'eUtranCellRelationId',
                                             'EUtranCellRelationId', 'EUtranFreqRelation',
                                             'neighborCellRef', 'isHoAllowed'})
    rel = rel.dropna(subset=['EUtranCell'])
    rel['EUtranCellRelationId'] = _coalesce(rel, 'eUtranCellRelationId', 'EUtranCellRelationId')
    ref = rel['neighborCellRef'].fillna('').astype(str)
    interna = ref.str.extract(r',vsDataEUtranCell(?:FDD|TDD)=([^,]+)$', expand=False)
    externa = ref.str.extract(r',vsDataExternalEUtranCell(?:FDD|TDD)?=([^,]+)$', expand=False)
    ids = externa.str.extract(r'^(\d+)-(\d+)-(\d+)$')

    chave = lte[['eNBId', 'cellId', 'CELL']].copy()
    chave['_e'] = pd.to_numeric(chave['eNBId'], errors='coerce')
    chave['_c'] = pd.to_numeric(chave['cellId'], errors='coerce')
    chave = chave.dropna(subset=['_e', '_c']).drop_duplicates(subset=['_e', '_c'])
    por_id = pd.DataFrame({'_e': pd.to_numeric(ids[1], errors='coerce'),
                           '_c': pd.to_numeric(ids[2], errors='coerce')}, index=rel.index)
    por_id = por_id.reset_index().merge(chave[['_e', '_c', 'CELL']], on=['_e', '_c'], how='left'
                                        ).set_index('index')['CELL']
    nome_ext = externa.where(ids[0].isna())
    rel['CELL_tgt'] = interna.fillna(por_id).fillna(nome_ext)
    no_da_celula = lte.drop_duplicates(subset=['CELL']).set_index('CELL')['eNB']
    rel['eNB_tgt'] = rel['CELL_tgt'].map(no_da_celula)
    rel = rel.rename(columns={'EUtranCell': 'CELL', 'EUtranFreqRelation': 'Freq_tgt'})
    rel['UF'] = rc.municipio_serie(rel['eNB'])
    rel['MO'] = 'EUtranCellRelation'
    return rel[['MO', 'UF', 'eNB', 'CELL', 'EUtranCellRelationId', 'Freq_tgt', 'isHoAllowed',
                'neighborCellRef', 'CELL_tgt', 'eNB_tgt']]


# ---------------------------------------------------------------------------
# MANDO
# ---------------------------------------------------------------------------

def ler_mando(arquivo: Path) -> pd.DataFrame:
    """Uma linha por celula, com os campos fisicos ja em unidade do Tool Box."""
    m = pd.read_csv(arquivo, dtype=str, encoding="utf-8-sig", low_memory=False)
    m = m.rename(columns=lambda c: c.strip())
    m['cell'] = m['C_UTRANCell_Name'].astype(str).str.strip()
    # Celula repetida no export (CUL1003 e ORO1263 vieram em dobro): fica a que
    # esta no ar; empate fica a primeira.
    m['_no_ar'] = m['C_Status'].astype(str).str.strip().str.lower().eq('on air')
    m = m.sort_values('_no_ar', ascending=False, kind='stable').drop_duplicates(subset=['cell'])

    def num(c):
        return pd.to_numeric(m[c], errors='coerce') if c in m.columns else pd.Series(np.nan, index=m.index)

    out = pd.DataFrame({
        'cell': m['cell'],
        'no_mando': m.get('CC_NodebID'),
        'face_mando': m.get('C_Face'),
        'tec_mando': m.get('C_Tech'),
        'status_mando': m.get('C_Status'),
        'site_name': m.get('CS_Name'),
        'cidade': m.get('T_Town_Name'),
        'lat_site': num('L_Latitude'),
        'lon_site': num('L_Longitude'),
        'lat_antena': num('A_Latitude'),
        'lon_antena': num('A_Longitude'),
        'azimute': num('A_Azimuth_TN') % 360,
        'tilt_mec': num('A_Mechanical_Tilt'),
        'tilt_ele': num('C_Electrical_Tilt'),
        'altura_m': (num('A_Height_AGL_Ft') * PES_PARA_METROS).round(1),
        'beamwidth': num('AC_H_Beam_Width_Deg'),
        'antena': m.get('AC_Model'),
        'mimo': m.get('C_MIMO_Type'),
        'cobertura': m.get('A_Coverage'),
        'classe': m.get('CS_Class'),
        'cluster': m.get('CS_Op_Cluster'),
        'morfologia': m.get('CS_Morphology'),
    })
    indoor = (out['cobertura'].astype(str).str.strip().str.lower().eq('indoor')
              | out['classe'].astype(str).str.strip().str.lower().eq('indoor'))
    out['site_type'] = np.where(indoor, 'Indoor', 'Outdoor')
    p = rc.partes_celula_serie(out['cell'])
    out['site'] = p['site']
    out['setor'] = p['setor']
    out['tec'] = p['tec']
    return out.reset_index(drop=True)


# ---------------------------------------------------------------------------
# Campos fisicos (so MANDO)
# ---------------------------------------------------------------------------

def _moda_azimute(serie: pd.Series) -> float:
    """Moda do azimute; no empate, o de menor dispersao circular.

    Mesma regra do `circular_azimuth_mode` do cellref_LTE_v2 da Vivo. Media de
    azimutes diferentes criaria uma direcao que nenhuma antena tem.
    """
    v = pd.to_numeric(serie, errors='coerce').dropna() % 360
    if v.empty:
        return np.nan
    contagem = v.value_counts()
    candidatos = contagem[contagem == contagem.max()].index.to_numpy(dtype=float)
    if len(candidatos) == 1:
        return float(candidatos[0])
    valores = v.to_numpy(dtype=float)

    def dispersao(c):
        return float(np.abs((valores - c + 180) % 360 - 180).sum())

    return float(min(candidatos, key=lambda c: (dispersao(c), c)))


def _primeiro_modo(s: pd.Series):
    m = s.dropna().mode()
    return m.iloc[0] if not m.empty else np.nan


def _fisico(rede: pd.DataFrame, mando: pd.DataFrame, log: Callable[[str], None]) -> pd.DataFrame:
    """Campos fisicos para cada celula da rede (LTE e NR juntas), so do MANDO.

    `rede`: colunas cell, no, tec. Celula sem dado no MANDO (nem dela nem de uma
    irma do mesmo site+setor) fica em branco — como no cellref da Vivo.
    """
    df = rede.copy()
    df['site'] = rc.site_da_celula_serie(df['cell'], df['no'])
    df['setor'] = rc.setor_serie(df['cell'])
    m = mando.set_index('cell')

    # ---------- coordenada: posicao do SITE no MANDO ----------
    xy = mando.dropna(subset=['lat_site', 'lon_site']).groupby('site')[['lat_site', 'lon_site']].median()
    df['Latitude'] = df['site'].map(xy['lat_site'])
    df['Longitude'] = df['site'].map(xy['lon_site'])

    # ---------- campos da propria celula no MANDO ----------
    for col in ['azimute', 'tilt_mec', 'tilt_ele', 'altura_m', 'beamwidth', 'antena', 'mimo',
                'site_type', 'site_name', 'classe', 'cluster', 'morfologia']:
        df[col] = df['cell'].map(m[col])

    # ---------- irmas do mesmo setor no MANDO (mesma tecnologia antes, depois qualquer) ----------
    num = ['tilt_mec', 'tilt_ele', 'altura_m', 'beamwidth']
    base = mando[mando['setor'].fillna('') != '']
    for chave in (['site', 'setor', 'tec'], ['site', 'setor']):
        if base.empty:
            break
        az = base.dropna(subset=['azimute']).groupby(chave)['azimute'].agg(_moda_azimute)
        outros = base.groupby(chave)[num].median()
        texto = base.groupby(chave)[['antena', 'mimo', 'site_type']].agg(_primeiro_modo)
        idx = pd.MultiIndex.from_frame(df[chave])
        f = df['azimute'].isna()
        df.loc[f, 'azimute'] = az.reindex(idx).values[f.values]
        for c in num:
            f = df[c].isna()
            df.loc[f, c] = outros[c].reindex(idx).values[f.values]
        for c in ['antena', 'mimo', 'site_type']:
            f = df[c].isna()
            df.loc[f, c] = texto[c].reindex(idx).values[f.values]

    # nome do site e dados de site: qualquer celula do site no MANDO
    por_site = mando.groupby('site')[['site_name', 'classe', 'cluster', 'morfologia']].agg(_primeiro_modo)
    for c in ['site_name', 'classe', 'cluster', 'morfologia']:
        f = df[c].isna()
        df.loc[f, c] = df.loc[f, 'site'].map(por_site[c])

    df['beamwidth'] = df['beamwidth'].fillna(BEAMWIDTH_PADRAO)
    df['azimute'] = df['azimute'].round(1)
    sem_xy, sem_az = int(df['Latitude'].isna().sum()), int(df['azimute'].isna().sum())
    if sem_xy or sem_az:
        log(f"  [WARN] not in MANDO (left blank): {sem_xy} cells without coordinates, "
            f"{sem_az} without azimuth")
    return df


def _geografia(df: pd.DataFrame, col_no: str) -> pd.DataFrame:
    cod = rc.municipio_serie(df[col_no])
    mun = rc.municipios()
    nome = cod.map({k: v['nome'] for k, v in mun.items()})
    reg = cod.map({k: v['regiao'] for k, v in mun.items()}).fillna(rc.SEM_REGIAO)
    return pd.DataFrame({'UF': cod, 'MUNICIPIO': nome, 'Regional': reg}, index=df.index)


def construir(pasta_rede, arquivo_mando, pasta_saida,
              log: Optional[Callable[[str], None]] = None) -> dict:
    """Gera o cadastro Claro. Devolve o resumo (tambem gravado em cadastro_resumo.json)."""
    log = log or print
    t0 = time.time()
    pasta_rede, pasta_saida = Path(pasta_rede), Path(pasta_saida)
    pasta_saida.mkdir(parents=True, exist_ok=True)

    log("Reading the network (4G)...")
    lte = _rede_lte(pasta_rede)
    log(f"  {len(lte):,} LTE cells")
    log("Reading the network (5G)...")
    nr = _rede_nr(pasta_rede)
    log(f"  {len(nr):,} NR cells")
    log("Reading 4G->4G relations...")
    rel = _relacoes_lte(pasta_rede, lte)
    log(f"  {len(rel):,} relations, target resolved for {rel['CELL_tgt'].notna().mean():.1%}")
    log(f"Reading MANDO ({Path(arquivo_mando).name})...")
    mando = ler_mando(Path(arquivo_mando))
    log(f"  {len(mando):,} cells in MANDO")

    rede = pd.concat([
        pd.DataFrame({'cell': lte['CELL'], 'no': lte['eNB'], 'tec': '4'}),
        pd.DataFrame({'cell': nr['nRCellCUId'], 'no': nr['eNB'], 'tec': '5'}),
    ], ignore_index=True)
    fis = _fisico(rede, mando, log)
    fis_lte = fis[fis['tec'] == '4'].drop_duplicates(subset=['no', 'cell']).set_index(['no', 'cell'])
    fis_nr = fis[fis['tec'] == '5'].drop_duplicates(subset=['no', 'cell']).set_index(['no', 'cell'])

    # ---------------- EUtranCell_TDD_FDD ----------------
    out = lte.copy()
    out = pd.concat([out, _geografia(out, 'eNB')], axis=1)
    f = fis_lte.reindex(pd.MultiIndex.from_frame(out[['eNB', 'CELL']]))
    p = rc.partes_celula_serie(out['CELL'])
    out['CN'] = ''
    out['BAIRRO'] = ''
    out['ENDERECO'] = ''
    out['catm1SupportEnabled'] = ''
    out['Site_Name'] = f['site_name'].values
    out['Latitude'] = f['Latitude'].values
    out['Longitude'] = f['Longitude'].values
    out['Azimute'] = f['azimute'].values
    out['Altura'] = f['altura_m'].values
    out['SiteType'] = f['site_type'].values
    out['Site'] = rc.site_da_celula_serie(out['CELL'], out['eNB'])
    out['Setor'] = p['setor'].fillna('')
    out['Portadora'] = p['portadora'].fillna('')
    out['Banda'] = out['earfcndl'].map(rc.banda_lte).astype('Int64')
    out['Radio'] = p['radio'].fillna('')
    out['Beamwidth'] = f['beamwidth'].values
    out['MechanicalTilt'] = f['tilt_mec'].values
    out['ElectricalTilt'] = f['tilt_ele'].values
    out['MIMO'] = f['mimo'].values
    out['AntennaType'] = f['antena'].values
    out['Classe'] = f['classe'].values
    out['Cluster'] = f['cluster'].values
    out['Morfologia'] = f['morfologia'].values
    out = out[COLUNAS_LTE].sort_values(['UF', 'eNB', 'CELL'])
    out.to_csv(pasta_saida / 'EUtranCell_TDD_FDD.csv', index=False, encoding='ISO-8859-1', errors='replace')
    out.to_csv(pasta_saida / 'EUtranCell_TDD_FDD.txt', sep='\t', index=False, encoding='ISO-8859-1', errors='replace')
    log(f"EUtranCell_TDD_FDD: {len(out):,} cells")

    # ---------------- cellref_5g ----------------
    n5 = nr.copy()
    geo = _geografia(n5, 'eNB')
    f = fis_nr.reindex(pd.MultiIndex.from_frame(n5[['eNB', 'nRCellCUId']]))
    p = rc.partes_celula_serie(n5['nRCellCUId'])
    c5 = pd.DataFrame(index=n5.index)
    c5['REGION'] = geo['Regional']
    c5['UF'] = geo['UF']
    c5['MARKET'] = 'CLARO'
    c5['CN'] = ''
    c5['MUNICIPIO'] = geo['MUNICIPIO']
    c5['BAIRRO'] = ''
    c5['ENDERECO'] = ''
    c5['SiteID'] = n5['eNB']
    c5['Site_Name'] = f['site_name'].values
    c5['Cellname'] = n5['nRCellCUId']
    c5['GNodeBID'] = n5['gNBId']
    c5['Longitude'] = f['Longitude'].values
    c5['Latitude'] = f['Latitude'].values
    c5['SectorID'] = n5['nRCellCUId']
    c5['Cellname.1'] = n5['nRCellCUId']
    c5['administrativeState'] = n5['administrativeState']
    c5['cellState'] = n5['cellState']
    c5['NCI'] = n5['nCI']
    c5['DL_NR_ARFCN'] = n5['ssb_real']
    c5['NR_PCI'] = n5['nRPCI']
    c5['MCC'] = n5['pLMNId_mcc'].fillna(rc.MCC)
    c5['MNC'] = n5['pLMNId_mnc'].fillna(rc.MNC)
    c5['NR_TrackingAreaCode'] = n5['nRTAC']
    c5['Azimuth'] = f['azimute'].values
    c5['Beamwidth'] = f['beamwidth'].values
    c5['MechanicalTilt'] = f['tilt_mec'].values
    c5['ElectricalTilt'] = f['tilt_ele'].values
    c5['AntennaType'] = f['antena'].values
    c5['Vendor'] = 'ERICSSON'
    # Band: a PORTADORA (N41, N66, N261) — e o que o filtro de portadoras do
    # Viewer mostra. Na Vivo e a frequencia em MHz.
    c5['Band'] = p['portadora'].map(rc.portadora_rotulo)
    c5['SiteType'] = f['site_type'].values
    c5['EPRE'] = np.nan
    c5['CableLossDL'] = np.nan
    c5['Height'] = f['altura_m'].values
    c5['Technology_Name'] = '5G NR'
    c5['Category_Name'] = 'NR_' + c5['Band'].fillna('')
    c5['Site'] = rc.site_da_celula_serie(n5['nRCellCUId'], n5['eNB'])
    c5['Setor'] = p['setor'].fillna('')
    c5['Portadora'] = p['portadora'].fillna('')
    c5['Radio'] = p['radio'].fillna('')
    c5['MIMO'] = f['mimo'].values
    c5['Classe'] = f['classe'].values
    c5['Cluster'] = f['cluster'].values
    c5['Morfologia'] = f['morfologia'].values
    c5['operationalState'] = n5['operationalState']
    # CGI do alvo (mcc+mnc-gNBId-cellLocalId): e por ele que o pos-processamento
    # resolve vizinha 5G FORA do cluster, onde so ha o external.
    c5['cellLocalId'] = pd.to_numeric(n5['cellLocalId'], errors='coerce').astype('Int64')
    ok = n5['gNBId'].notna() & n5['cellLocalId'].notna()
    c5['CGI'] = np.where(ok, c5['MCC'].astype(str) + c5['MNC'].astype(str) + '-' + n5['gNBId'].astype(str)
                         + '-' + n5['cellLocalId'].astype(str), '')
    c5 = c5[COLUNAS_NR].sort_values(['UF', 'SiteID', 'Cellname'])
    for col in ['GNodeBID', 'NCI', 'DL_NR_ARFCN', 'NR_PCI', 'MCC', 'MNC', 'NR_TrackingAreaCode']:
        c5[col] = pd.to_numeric(c5[col], errors='coerce').astype('Int64')
    c5.to_excel(pasta_saida / 'cellref_5g.xlsx', index=False)
    log(f"cellref_5g: {len(c5):,} cells")

    # ---------------- arquivos da rede inteira ----------------
    rel.to_csv(pasta_saida / 'EUtranCellRelation.txt', sep='\t', index=False)
    log(f"EUtranCellRelation (whole network): {len(rel):,} relations")
    du = _ler(pasta_rede, "NRCellDU")
    du.insert(0, 'UF', rc.municipio_serie(du['eNB']))
    du.to_csv(pasta_saida / '5G_NRCellDU.txt', sep='\t', index=False)
    try:
        _ler(pasta_rede, "Slot").to_csv(pasta_saida / 'Slot.txt', sep='\t', index=False)
    except FileNotFoundError:
        pass
    # Saidas que este gerador deixou de produzir em 30/11/2026: apagar a copia
    # velha para ninguem ler um arquivo de outra geracao.
    for velho in ('AddressIPv4_X2.txt', 'cadastro_alertas.xlsx'):
        (pasta_saida / velho).unlink(missing_ok=True)

    # ---------------- resumo ----------------
    so_mando = sorted(set(mando['cell']) - set(fis['cell']))
    resumo = {
        'gerado_em': datetime.now().isoformat(timespec='seconds'),
        'rede': str(pasta_rede),
        'mando': str(arquivo_mando),
        'celulas_lte': int(len(out)),
        'celulas_nr': int(len(c5)),
        'relacoes_lte': int(len(rel)),
        'relacoes_alvo_resolvido': float(round(rel['CELL_tgt'].notna().mean(), 4)),
        'celulas_fora_do_mando': int((~fis['cell'].isin(mando['cell'])).sum()),
        'celulas_so_no_mando': len(so_mando),
        'celulas_sem_coordenada': int(fis['Latitude'].isna().sum()),
        'celulas_sem_azimute': int(fis['azimute'].isna().sum()),
        'segundos': round(time.time() - t0, 1),
    }
    with open(pasta_saida / 'cadastro_resumo.json', 'w', encoding='utf-8') as fjs:
        json.dump(resumo, fjs, indent=2, ensure_ascii=False)
    log(f"Cellref ready in {resumo['segundos']} s: {pasta_saida}")
    return resumo


_RE_MANDO = re.compile(r'^mando_cells_(\d{4}-\d{2}-\d{2})\.csv(\.zip)?$', re.I)


def achar_mando(caminho) -> Path:
    """Arquivo do MANDO a usar: o proprio arquivo, ou o mais novo da pasta.

    Na pasta vale `mando_cells_<AAAA-MM-DD>.csv` (ou `.csv.zip`, como vem do
    portal); o mais novo e o da maior data no nome e, na mesma data, o `.csv`.
    """
    p = Path(caminho)
    if p.is_file():
        return p
    if not p.is_dir():
        raise FileNotFoundError(f"MANDO not found: {p}")
    achados = []
    for arq in p.iterdir():
        m = _RE_MANDO.match(arq.name)
        if m and arq.is_file():
            achados.append((m.group(1), m.group(2) is None, arq))
    if not achados:
        raise FileNotFoundError(f"No mando_cells_<YYYY-MM-DD>.csv (or .csv.zip) in {p}")
    return max(achados, key=lambda t: (t[0], t[1]))[2]


def _main(argv: list[str]) -> int:
    if len(argv) < 3:
        print("usage: python cadastro_claro.py <pasta_txt_rede> <mando.csv | pasta> <pasta_cadastro>")
        return 2
    pasta_rede, mando, pasta_saida = argv[0], argv[1], argv[2]
    if not Path(pasta_rede).is_dir():
        print(f"ERROR: network TXT folder not found: {pasta_rede}")
        return 1
    # A saida grava EUtranCellRelation.txt, Slot.txt e 5G_NRCellDU.txt: na pasta
    # do parser trocaria o TXT da rede pelo do cadastro.
    if Path(pasta_saida).resolve() == Path(pasta_rede).resolve():
        print(f"ERROR: the cellref folder must be different from the network TXT folder ({pasta_rede}).")
        return 1
    try:
        rc.exige_pasta_claro(pasta_saida)
        mando = achar_mando(mando)
        resumo = construir(pasta_rede, mando, pasta_saida)
    except (ValueError, FileNotFoundError) as e:
        print(f"ERROR: {e}")
        return 1
    print(json.dumps(resumo, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
