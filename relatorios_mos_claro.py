# -*- coding: utf-8 -*-
"""Relatorios "LTE MOs" e "5G MOs" da Claro PR — os mesmos arquivos da Vivo.

Na Vivo estas pastas (`Vivo Reports/LTE/LTE MOs` e `5G/5G MOs`) sao gravadas pelos
notebooks semanais 3, 4, 5 e 6. Aqui o trecho de cada notebook que grava nelas foi
portado com os mesmos arquivos, colunas e criterios; muda so a regra da rede:

    Vivo                                    Claro (regras_claro)
    UF = eNB[-2:]                           UF = municipio (3 letras do no)
    Regional = mapa de UF (N, BASE)         Regional = regiao operacional
    MUNICIPIO/BAIRRO do SCIENCE             MUNICIPIO do cadastro de municipios; BAIRRO vazio
    Banda pela 1a letra da celula           Banda pela portadora do nome / EARFCN (B66 -> 66)
    RetSubUnit.FREQ = fim do userLabel      FREQ = portadora(s) da(s) celula(s) do userLabel
    SectorCarrier: id = nome da celula      CELL = celula cujo sectorCarrierRef aponta o MO
    tilt_setor_LTE: setor = digito,         setor = letra da celula; uma coluna Tilt_<portadora>
      colunas Tilt_700/1800/2600/2100/2300    por portadora LTE da Claro
    fisico do cellref da Vivo               fisico do cadastro da Claro (MANDO); sem cadastro = branco

Arquivos (semana = %U + 1, a mesma numeracao dos notebooks):
    LTE MOs: RetSubUnit.csv, TermPointToMme.csv, SectorCarrier.csv, CellSleepFunction.csv,
             ENodeBFunction_<sem>.csv, DT_Info_LTE_<sem>.csv, tilt_setor_LTE.csv,
             EUtranCell_TDD_FDD.csv
    5G MOs:  AddressIPv4.csv, 5G_RET_CommonBeamforming.csv, MOs_5G_W<sem>.xlsx
O NbIotCell.csv da Vivo nao existe aqui: a Claro nao tem NB-IoT (nao ha o MO no dump).

Entradas: os TXT do parser (dump da rede), a pasta do "Process MOs" da Claro (alvo dos
TermPoints ja resolvido pela regra da Claro) e, se houver, a pasta do cadastro
(`EUtranCell_TDD_FDD.csv` do cellref da Claro, para os campos fisicos).

    python relatorios_mos_claro.py <pasta_txt> <pasta_mos> <pasta_relatorios> [pasta_cadastro] [--semana N]
"""
from __future__ import annotations

import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

import regras_claro as rc
import cadastro_claro as cad

_ENCODING_TXT = 'latin-1'   # o que o xml_to_txt grava

# Portadoras LTE da Claro (skill claro-rede-pr): uma coluna Tilt_<portadora> cada.
PORTADORAS_LTE = ('B04', 'B05', 'B12', 'B41', 'B46', 'B48', 'B66')

# Celula no userLabel do RET: <site>_<portadora>_<tecnologia>_<radio>_<setor>_<indice>.
# Tecnologia qualquer digito: ha RET de 3G (B02_3) que so entra no FREQ.
_RE_CELULA_RET = re.compile(r'[A-Z]{3}\d{4}_([A-Z0-9]{3})_(\d)_[A-Z]{2}_([A-Z])_\d+')

# Colunas da EUtranCell_TDD_FDD da Vivo (5_MOs_TDD), sem as que so a Claro tem.
COLUNAS_EUTRANCELL = cad.COLUNAS_LTE[:cad.COLUNAS_LTE.index('Tipo') + 1]
FISICO = ['Site_Name', 'Latitude', 'Longitude', 'Azimute', 'Altura', 'SiteType']

# ---- Colunas copiadas dos notebooks da Vivo (mesma ordem; nao editar a mao) ----
# 4_MOs_Camilo, ENodeBFunction
COLUNAS_ENODEB = [
    'FileName', 'MO', 'UF', 'MUNICÍPIO', 'BAIRRO', 'eNB', 'alignTtiBundWUlTrigSinr',
    'allowMocnCellLevelCommonTac', 'altNasBackTo', 'biasThpWifiMobility',
    'caAwareMfbiIntraCellHo', 'caUnknownImeisvEnabled', 'checkEmergencySoftLock',
    'combCellSectorSelectThreshRx', 'combCellSectorSelectThreshTx', 'csfbForDualRadioUE',
    'csfbMeasFromIdleMode', 'csfbUseRegisteredLai', 'csmMinHighHitThreshold',
    'dlMaxWaitingTimeGlobal', 'dnsLookupOnTai', 'dnsLookupTimer', 'dscpLabel',
    'ductIntCharInfoScheme', 'enabledUlTrigMeas', 'eNBId', 'endcDataUsageReportEnabled',
    'endcPowerOffsetLte', 'endcS1OverlapMode', 'endcSplitAllowedMoVoice',
    'endcSplitAllowedNonDynPwrShUe', 'endcX2IpAddrViaS1Active', 'eNodeBFunctionId',
    'ENodeBFunctionId', 'eNodeBPlmnId_mcc', 'eNodeBPlmnId_mnc', 'eNodeBPlmnId_mncLength',
    'eranUlCompReSelectLinkTime', 'eranVlanPortRef', 'extendedWaitTimeNb',
    'forcedSiTunnelingActive', 'gtpuErrorIndicationDscp', 'inactivitySupervisionTimerNb',
    'initPreschedulingEnable', 'interEnbCaTunnelDscp', 'interEnbUlCompTunnelDscp',
    'intraEnbHoNasNonDelIndCause', 'ipAddress', 'iuaBbmResourceLimit', 'licCapDistrMethod',
    'licConnectedUsersPercentileConf', 'licDlBbPercentileConf', 'licDlPrbPercentileConf',
    'licUlBbPercentileConf', 'licUlPrbPercentileConf', 'maxNoCellsNaccCsfb',
    'maxNoCellsNaccSessionCont', 'maxNrOfEnbPartnersEranUlComp', 'maxNrOfInterEnbUlCompLbm',
    'maxRandc', 'measuringEcgiWithAgActive', 'mfbiFbipOnX2Enabled', 'mfbiSupport',
    'mfbiSupportPolicy', 'minRandc', 'mtRreWithoutNeighborActive', 'nbRrcConnReestActive',
    'nnsfMode', 'obsMode', 'obsProtectionAutoTargetMode', 'obsStatus', 'pdbMeasurementDelta',
    'prioritizeAdditionalBands', 'pwsPersistentStorage', 'randUpdateInterval', 'release',
    'releaseInactiveUesInactTime', 'releaseInactiveUesMpLoadLevel', 'rrcConnReestActive',
    's1GtpuEchoDscp', 's1GtpuEchoEnable', 's1GtpuEchoFailureAction', 's1GtpuEchoInterval',
    's1HODirDataPathAvail', 's1RetryTimer', 'sctpRef', 'softLockRwRWaitTimerInternal',
    'softLockRwRWaitTimerOperator', 'srsPeriodicityTdd', 'tddVoipDrxProfileId',
    'thpWifiMobilityStatus', 'timeAndPhaseSynchAlignment', 'timeAndPhaseSynchCritical',
    'timePhaseMaxDeviation', 'timePhaseMaxDeviationCdma2000', 'timePhaseMaxDeviationEdrx',
    'timePhaseMaxDeviationIeNbCa', 'timePhaseMaxDeviationMbms', 'timePhaseMaxDeviationOtdoa',
    'timePhaseMaxDeviationSib16', 'timePhaseMaxDeviationTdd', 'timePhaseMaxDeviationTdd1',
    'timePhaseMaxDeviationTdd2', 'timePhaseMaxDeviationTdd3', 'timePhaseMaxDeviationTdd4',
    'timePhaseMaxDeviationTdd5', 'timePhaseMaxDeviationTdd6', 'timePhaseMaxDeviationTdd7',
    'timePhaseMaxDevIeNBUlComp', 'tMoVoiceBearerEstSupervision', 'tOutgoingHoExecCdma1xRtt',
    'tRelocOverall', 'tS1HoCancelTimer', 'tWaitForConnEstInd', 'ulHeavyUeBsrHyst',
    'ulHeavyUeBsrThresh', 'ulHeavyUeBsrThUlCaFactor', 'ulHeavyUeDetectTime',
    'ulHeavyUeDetectTimeOffset', 'ulMaxWaitingTimeGlobal', 'ulPhyProcResTradingEnabled',
    'ulSchedulerDynamicBWAllocationEnabled', 'upIpAddress', 'upIpAddressRef',
    'useBandPrioritiesInSCellEval', 'useBandPrioritiesInSib1', 'useFullResumeId', 'userLabel',
    'x2BlackList_enbId', 'x2BlackList_mcc', 'x2BlackList_mnc', 'x2BlackList_mncLength',
    'x2GtpuEchoDscp', 'x2GtpuEchoEnable', 'x2IpAddrViaS1Active', 'x2retryTimerMaxAuto',
    'x2retryTimerStart', 'x2SetupTwoWayRelations', 'zzzTemporary10', 'zzzTemporary11',
    'zzzTemporary12', 'zzzTemporary13', 'zzzTemporary16', 'zzzTemporary18', 'zzzTemporary21',
    'zzzTemporary22', 'zzzTemporary23', 'zzzTemporary24', 'zzzTemporary25', 'zzzTemporary26',
    'zzzTemporary28', 'zzzTemporary3', 'zzzTemporary32', 'zzzTemporary33', 'zzzTemporary34',
    'zzzTemporary35', 'zzzTemporary36', 'zzzTemporary37', 'zzzTemporary39', 'zzzTemporary40',
    'zzzTemporary41', 'zzzTemporary42', 'zzzTemporary43', 'zzzTemporary47', 'zzzTemporary48',
    'zzzTemporary49', 'zzzTemporary5', 'zzzTemporary50', 'zzzTemporary51', 'zzzTemporary52',
    'zzzTemporary53', 'zzzTemporary54', 'zzzTemporary55', 'zzzTemporary56', 'zzzTemporary57',
    'zzzTemporary58', 'zzzTemporary61', 'zzzTemporary62', 'zzzTemporary64', 'zzzTemporary65',
    'zzzTemporary66', 'zzzTemporary67', 'zzzTemporary68', 'zzzTemporary69', 'zzzTemporary70',
    'zzzTemporary71', 'zzzTemporary74', 'zzzTemporary75', 'zzzTemporary76', 'zzzTemporary77',
    'zzzTemporary9',
]

# 6_MOs_5G, NRCellCU
COLUNAS_NRCELLCU = [
    'MO', 'UF', 'eNB', 'nRCellCUId', 'cellLocalId', 'cellState', 'pLMNId_mcc', 'pLMNId_mnc',
    'gNBId', 'CGI', 'nRFrequency', 'hiPrioDetEnabled', 'intraFreqMCCellProfileRef',
    'mcfbCellProfileRef', 'mcpcPCellEnabled', 'mcpcPSCellEnabled', 'nCI', 'nRFrequencyRef',
    'nRTAC', 'pmUeIntraFreqEnabled', 'primaryPLMNId_mcc', 'primaryPLMNId_mnc', 'pSCellCapable',
    'qHyst', 'reservedBy', 'serviceState', 'sNonIntraSearchP', 'threshServingLowP',
    'transmitSib2', 'transmitSib4', 'transmitSib5', 'ueMCCellProfileRef',
]

# 6_MOs_5G, GNBCUCPFunction
COLUNAS_GNBCUCP = [
    'MO', 'UF', 'eNB', 'endpointResourceRef', 'gNBCUCPFunctionId', 'gNBId', 'pLMNId_mcc',
    'pLMNId_mnc', 'gNBIdLength', 'maxCommonProcTime', 'maxNgRetryTime', 'nasInactivityTime',
    'ngcDedProcTime', 'ribTmAutoMax', 'rrcReestSupportType', 'tDcOverall', 'xnIpAddrViaNgActive',
]

# 6_MOs_5G, GNBDUFunction (caVlanPortRef duas vezes, como no notebook)
COLUNAS_GNBDU = [
    'MO', 'UF', 'eNB', 'caVlanPortRef', 'gNBId', 'altDepHServAdapUPProfEnabled',
    'autoLockDelay', 'capacityAllocationPolicy', 'caVlanPortRef', 'dlBbCapacityMaxLimit',
    'dlBbCapacityNet', 'dUpLMNId_mcc', 'dUpLMNId_mnc', 'dynTACConfigEnabled',
    'endpointResourceRef', 'gNBDUFunctionId', 'gNBDUId', 'gNBIdLength',
    'multiTddPatternSmEnabled', 'pimCancAutoConfigEnabled', 'pwsEtwsPrimaryInd',
    'servAdapUPProfDepHEnabled', 'ulBbCapacityMaxLimit', 'ulBbCapacityNet',
]

# 6_MOs_5G, TermPointToENodeB
COLUNAS_TP_ENODEB = [
    'MO', 'UF', 'eNB', 'ManagedElement', 'administrativeState', 'availabilityStatus',
    'operationalState', 'termPointToENodeBId', 'ExternalENodeBFunction',
    'termPointToENodeBId_Aux', 'Ancora',
]

# 6_MOs_5G, TermPointToGNB
COLUNAS_TP_GNB = [
    'MO', 'UF', 'eNB', 'Ancora', 'administrativeState', 'availabilityStatus', 'createdBy',
    'ipAddress', 'ipsecEpAddress', 'ipv6Address', 'operationalState', 'termPointToGNBId',
    'ExternalGNodeBFunction', 'termPointToGNB_gNBId', 'upIpAddress', 'usedIpAddress',
]

# 6_MOs_5G, TermPointToAmf
COLUNAS_AMF = [
    'Regional', 'MO', 'UF', 'eNB', 'administrativeState', 'amfName', 'defaultAmf',
    'ipv4Address1', 'ipv4Address2', 'ipv6Address1', 'ipv6Address2', 'operationalState',
    'pLMNIdList_mcc', 'pLMNIdList_mnc', 'pwsRestartHandling', 'relativeCapacity',
    'servedGuamiList_amfPointer', 'servedGuamiList_amfRegionId', 'servedGuamiList_amfSetId',
    'servedGuamiList_mcc', 'servedGuamiList_mnc', 'sNSSAIList_sd', 'sNSSAIList_sst',
    'termPointToAmfId', 'usedIpAddress',
]

# 6_MOs_5G, TermPointToGNBDU
COLUNAS_TP_GNBDU = [
    'Regional', 'MO', 'UF', 'eNB', 'gNBDUId', 'operationalState', 'termPointToGNBDUId',
    'usedIpAddress',
]

# 6_MOs_5G, TermPointToGNBCUCP
COLUNAS_TP_GNBCUCP = [
    'Regional', 'MO', 'UF', 'eNB', 'administrativeState', 'ipv4Address', 'ipv6Address',
    'operationalState', 'termPointToGNBCUCPId', 'usedIpAddress',
]

# 6_MOs_5G, NRSectorCarrier (nRSectorCarrierId duas vezes)
COLUNAS_NRSC = [
    'Regional', 'MO', 'UF', 'eNB', 'nRSectorCarrierId', 'NRSectorCarrier',
    'administrativeState', 'arfcnDL', 'arfcnUL', 'availabilityStatus', 'bbOnlyBackoffAllowed',
    'bSChannelBwDL', 'bSChannelBwUL', 'cbrsEnabled', 'configuredMaxTxPower',
    'dlCalibrationData_dlCalibrationActiveMethod', 'dlCalibrationData_dlCalibrationStatus',
    'dlCalibrationData_dlCalibrationSupportedMethods', 'dlCalibrationEnabled',
    'frameStartOffset', 'frequencyDL', 'frequencyUL', 'latitude', 'longitude',
    'massiveMimoSleepEnabled', 'maxAllowedEirpPsd', 'maxRegPowerLimit', 'maxTransmissionPower',
    'muEirpPmiDistBasedThreshold', 'noOfRxAntennas', 'noOfTxAntennas', 'noOfUsedRxAntennas',
    'noOfUsedTxAntennas', 'nRMicroSleepTxEnabled', 'nRSectorCarrierId', 'nullSteeringMode',
    'operationalState', 'pimAvoidDlMutingPeriod', 'pimAvoidLevel', 'powerBackoffMode',
    'powerBackoffOffset', 'radioTransmitPerfMode', 'reservedBy', 'scaledTransmissionPower',
    'sectorEquipmentFunctionRef', 'txDirection', 'txPowerChangeRate', 'txPowerPersistentLock',
    'txPowerRatio', 'ueAssistedPrecodingOptEnabled', 'ueAssistedPrecodingOptStatus',
    'ueAssistedPrecodingOptTimeGap', 'ulCalibrationData_ulCalibrationActiveMethod',
    'ulCalibrationData_ulCalibrationStatus', 'ulCalibrationData_ulCalibrationSupportedMethods',
]

# 6_MOs_5G, CommonBeamforming
COLUNAS_CBF = [
    'Regional', 'MO', 'UF', 'eNB', 'CELL', 'cbfMacroTaperType', 'commonBeamformingId',
    'coverageShape', 'digitalPan', 'digitalTilt', 'ssbBeams', 'usedCoverageShape',
    'usedDigitalPan', 'usedDigitalTilt',
]


# ---------------------------------------------------------------------------
# Utilitarios
# ---------------------------------------------------------------------------

def _ler(pasta: Path, nome: str, texto: bool = True) -> Optional[pd.DataFrame]:
    """TXT do parser/Process MOs; None se nao existe. `texto` = valores como no dump."""
    arq = Path(pasta) / f'{nome}.txt'
    if not arq.is_file():
        return None
    return pd.read_csv(arq, sep='\t', encoding=_ENCODING_TXT, low_memory=False,
                       dtype=str if texto else None)


def _no(df: pd.DataFrame) -> pd.DataFrame:
    """eNB = eNB, senao ManagedElement (como os notebooks)."""
    if 'eNB' in df and 'ManagedElement' in df:
        df['eNB'] = df['eNB'].combine_first(df['ManagedElement'])
    elif 'ManagedElement' in df:
        df['eNB'] = df['ManagedElement']
    return df


def _uf(nos: pd.Series) -> pd.Series:
    return rc.municipio_serie(nos.fillna(''))


def _regional(uf: pd.Series) -> pd.Series:
    mapa = {k: v['regiao'] for k, v in rc.municipios().items()}
    return uf.map(mapa).fillna(rc.SEM_REGIAO)


def _nome_municipio(uf: pd.Series) -> pd.Series:
    return uf.map({k: v['nome'] for k, v in rc.municipios().items()})


def _texto(df: pd.DataFrame, coluna: str) -> pd.Series:
    if coluna in df:
        return df[coluna].fillna('').astype(str)
    return pd.Series('', index=df.index, dtype=object)


def _sem_colunas_vazias(df: pd.DataFrame, minimo: int, manter=('eNB', 'UF', 'MO')) -> pd.DataFrame:
    """dropna(thresh=minimo, axis='columns') dos notebooks.

    O notebook roda na rede inteira; num dump de cluster com menos linhas que o
    minimo ele apagaria ate o eNB. O minimo fica limitado ao numero de linhas e
    os identificadores nunca saem.
    """
    minimo = max(1, min(minimo, len(df)))
    contagem = df.notna().sum()
    fica = [c for c in df.columns if contagem[c] >= minimo or c in manter]
    return df[fica]


def _selecionar(df: pd.DataFrame, colunas: list, log, nome: str) -> pd.DataFrame:
    """df.loc[:, colunas] do notebook; coluna que a Claro nao tem sai vazia (aviso)."""
    faltam = [c for c in dict.fromkeys(colunas) if c not in df.columns]
    if faltam:
        log(f'  [WARN] {nome}: columns absent in the Claro dump (left blank): {faltam}')
    out = df.reindex(columns=colunas)
    out.columns = _nomes_lidos(colunas)
    return out


def _nomes_lidos(colunas: list) -> list:
    """Nomes como o pandas le de volta um TXT com coluna repetida (x, x.1)."""
    vistos, out = {}, []
    for c in colunas:
        n = vistos.get(c, 0)
        out.append(c if n == 0 else f'{c}.{n}')
        vistos[c] = n + 1
    return out


def _com_indice(df: pd.DataFrame) -> pd.DataFrame:
    """Aba que a Vivo grava com indice e le de volta ('Unnamed: 0' na frente)."""
    out = df.copy()
    out.insert(0, 'Unnamed: 0', out.index)
    return out.reset_index(drop=True)


def _gravar(df: pd.DataFrame, destino: Path, log, **kwargs) -> None:
    """Grava num temporario e troca: arquivo aberto no Excel nao fica pela metade."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.stem + '.tmp' + destino.suffix)
    try:
        if destino.suffix.lower() == '.xlsx':
            with pd.ExcelWriter(tmp, engine='openpyxl') as writer:
                for aba, frame in df.items():
                    frame.to_excel(writer, sheet_name=aba, index=None)
            linhas = ', '.join(f'{aba} {len(f):,}' for aba, f in df.items())
        else:
            df.to_csv(tmp, **kwargs)
            linhas = f'{len(df):,} rows'
        os.replace(tmp, destino)
    finally:
        if tmp.exists():
            tmp.unlink()
    log(f'Saved: {destino} ({linhas})')


# ---------------------------------------------------------------------------
# LTE MOs
# ---------------------------------------------------------------------------

def _freq_ret(label) -> str:
    """Portadora(s) das celulas do userLabel ('B04-B66'); senao o fim do rotulo (Vivo)."""
    if pd.isna(label):
        return ''
    s = str(label)
    portadoras = list(dict.fromkeys(m.group(1) for m in _RE_CELULA_RET.finditer(s)))
    return '-'.join(portadoras) if portadoras else s.rsplit('_', 1)[-1]


def ret_sub_unit(rede: Path) -> Optional[pd.DataFrame]:
    """3_Arquivos_Glob_parquet, RetSubUnit."""
    df = _ler(rede, 'RetSubUnit')
    if df is None:
        return None
    df = _no(df)
    df['UF'] = _uf(df['eNB'])
    df['FREQ'] = df['userLabel'].map(_freq_ret) if 'userLabel' in df else ''
    df = df.drop(columns=['RetSubUnitId', 'retSubUnitId'], errors='ignore')
    return _sem_colunas_vazias(df, 1)


def term_point_to_mme(rede: Path) -> Optional[pd.DataFrame]:
    """3_Arquivos_Glob_parquet, TermPointToMme (gravado com o indice Regional)."""
    df = _ler(rede, 'TermPointToMme')
    if df is None:
        return None
    df = _no(df)
    df['UF'] = _uf(df['eNB'])
    df['Termpoint'] = _texto(df, 'TermPointToMmeId') + _texto(df, 'termPointToMmeId')
    df = df.drop(columns='termPointToMmeId', errors='ignore')
    df = _sem_colunas_vazias(df, 100, manter=('eNB', 'UF', 'MO', 'Termpoint')).copy()
    df['Regional'] = _regional(df['UF'])
    df = df.set_index('Regional')
    subset = [c for c in ('eNB', 'Termpoint', 'administrativeState') if c in df]
    return df.drop_duplicates(subset=subset)


def _celula_por_sector_carrier(rede: Path) -> pd.DataFrame:
    """(eNB, SectorCarrierId) -> CELL, pelo EUtranCellFDD/TDD.sectorCarrierRef.

    Na Vivo o id do SectorCarrier e o nome da celula; na Claro e um numero ('12') e
    o reservedBy do SectorCarrier nem sempre aponta a celula (UlCompGroup). A
    referencia da celula e a autoridade: uma por celula, nunca vazia (rede inteira).
    """
    partes = []
    for mo in ('EUtranCellFDD', 'EUtranCellTDD'):
        df = _ler(rede, mo)
        if df is None or 'sectorCarrierRef' not in df:
            continue
        df = _no(df)
        celula = cad._coalesce(df, f'e{mo[1:]}Id', f'{mo}Id')
        sc = df['sectorCarrierRef'].fillna('').str.extract(r'SectorCarrier=([^,]+)$')[0]
        partes.append(pd.DataFrame({'eNB': df['eNB'], 'SectorCarrierId': sc, 'CELL': celula}))
    if not partes:
        return pd.DataFrame(columns=['eNB', 'SectorCarrierId', 'CELL'])
    m = pd.concat(partes, ignore_index=True).dropna()
    # Uma celula por SectorCarrier na rede da Claro; se um dia houver mais, ficam todas.
    return m.groupby(['eNB', 'SectorCarrierId'], as_index=False)['CELL'].agg(
        lambda s: ';'.join(dict.fromkeys(s)))


def sector_carrier(rede: Path) -> Optional[pd.DataFrame]:
    """3_Arquivos_Glob_parquet, SectorCarrier."""
    df = _ler(rede, 'SectorCarrier')
    if df is None:
        return None
    df = _no(df)
    df['UF'] = _uf(df['eNB'])
    df['SectorCarrierId'] = _texto(df, 'SectorCarrierId') + _texto(df, 'sectorCarrierId')
    mapa = _celula_por_sector_carrier(rede)
    df = df.merge(mapa, on=['eNB', 'SectorCarrierId'], how='left')
    df['CELL'] = df['CELL'].fillna('')
    # B05 -> '5', como a coluna Banda do cadastro (rc.banda_lte); N261 -> '261'.
    df['Banda'] = rc.portadora_serie(df['CELL'].str.split(';').str[0]).map(
        lambda t: rc.banda_da_portadora(t).lstrip('0'))
    df = df.drop(columns='sectorCarrierId', errors='ignore')
    return _sem_colunas_vazias(df, 100, manter=('eNB', 'UF', 'MO', 'SectorCarrierId', 'CELL', 'Banda'))


def cell_sleep_function(rede: Path) -> Optional[pd.DataFrame]:
    """3_Arquivos_Glob_parquet, CellSleepFunction (a Vivo repete a coluna eNB)."""
    df = _ler(rede, 'CellSleepFunction')
    if df is None:
        return None
    df = _no(df)
    df = df.rename(columns={'EUtranCell': 'CELL'})
    df['UF'] = _uf(df['eNB'])
    df = _sem_colunas_vazias(df, 1).copy()
    df['Regional'] = _regional(df['UF'])
    mover = ['Regional', 'UF', 'eNB', 'CELL']
    todas = df.columns.tolist()
    primeiras = todas[:2]
    resto = [c for c in todas if c not in mover and c not in primeiras]
    return df[primeiras + [c for c in mover if c in df] + resto]


def enodeb_function(rede: Path, log) -> Optional[pd.DataFrame]:
    """4_MOs_Camilo, ENodeBFunction_<sem> (gravado com o indice FileName).

    Mesmo criterio da Vivo, inclusive o filtro do notebook: fica so o no com
    alignTtiBundWUlTrigSinr e allowMocnCellLevelCommonTac preenchidos.
    """
    df = _ler(rede, 'ENodeBFunction')
    if df is None:
        return None
    df = _no(df)
    df['UF'] = _uf(df['eNB'])
    df = _sem_colunas_vazias(df, 1).copy()
    df['MUNICÍPIO'] = _nome_municipio(df['UF'])
    df['BAIRRO'] = np.nan          # a Claro nao tem bairro no cadastro (o SCIENCE e da Vivo)
    filtro = ['alignTtiBundWUlTrigSinr', 'allowMocnCellLevelCommonTac']
    for c in filtro:
        if c not in df:
            df[c] = np.nan
    antes = len(df)
    df = df.dropna(subset=filtro)
    log(f'  ENodeBFunction: {len(df):,} of {antes:,} nodes kept by the notebook filter '
        f'(alignTtiBundWUlTrigSinr and allowMocnCellLevelCommonTac filled)')
    df = df.reindex(columns=COLUNAS_ENODEB)
    df = df.set_index('FileName')
    return df.drop_duplicates(subset='eNB')


def eutrancell_tdd_fdd(rede: Path, cadastro: Optional[Path], log) -> pd.DataFrame:
    """EUtranCell_TDD_FDD da Vivo (5_MOs_TDD): rede do dump atual + fisico do cadastro.

    A parte de rede sai do mesmo codigo do cadastro da Claro (`cadastro_claro`); os
    campos fisicos vem do `EUtranCell_TDD_FDD.csv` do cadastro, celula a celula.
    Celula que o cadastro nao tem (ou sem cadastro) fica com o fisico em branco.
    """
    lte = cad._rede_lte(rede)
    out = pd.concat([lte, cad._geografia(lte, 'eNB')], axis=1)
    for c in ('CN', 'BAIRRO', 'ENDERECO', 'catm1SupportEnabled'):
        out[c] = ''
    arq = Path(cadastro) / 'EUtranCell_TDD_FDD.csv' if cadastro else None
    if arq and arq.is_file():
        fis = pd.read_csv(arq, dtype=str, encoding='ISO-8859-1', keep_default_na=False,
                          usecols=lambda c: c in {'eNB', 'CELL', *FISICO})
        fis = fis.drop_duplicates(subset=['eNB', 'CELL'])
        out = out.merge(fis, on=['eNB', 'CELL'], how='left')
        sem = int(out['Latitude'].fillna('').eq('').sum())
        log(f'  Physical fields from {arq} ({sem:,} cells without coordinates, left blank)')
    else:
        for c in FISICO:
            out[c] = ''
        log('  [WARN] no Claro cellref (EUtranCell_TDD_FDD.csv): physical fields left blank. '
            'Run the Claro cellref (Cellrefs tab) to fill them.')
    return out[COLUNAS_EUTRANCELL].sort_values(['UF', 'eNB', 'CELL'])


def dt_info_lte(inventario: pd.DataFrame) -> pd.DataFrame:
    """5_MOs_TDD, DT_Info_LTE_<sem> (o arquivo compartilhado: inventario + Banda)."""
    df = inventario.copy()
    df['Banda'] = df['earfcndl'].map(rc.banda_lte).astype('Int64')
    df = df.rename(columns={'Latitude': 'LATITUDE', 'Longitude': 'LONGITUDE'})
    return df.drop(columns=['physicalLayerCellIdGroup', 'physicalLayerSubCellId', 'primaryPlmnReserved'])


def tilt_setor_lte(rede: Path) -> Optional[pd.DataFrame]:
    """5_MOs_TDD, tilt_setor_LTE: maior tilt eletrico por no, setor e portadora.

    Setor e portadora saem das celulas LTE escritas no userLabel do RET (um RET pode
    atender varias, separadas por '-'); RET sem celula LTE no rotulo (FREE...) sai,
    como o RET sem setor na Vivo.
    """
    df = _ler(rede, 'RetSubUnit')
    if df is None:
        return None
    df = _no(df)
    df['UF'] = _uf(df['eNB'])
    df['Regional'] = _regional(df['UF'])
    df['tilt'] = pd.to_numeric(df.get('electricalAntennaTilt'), errors='coerce')
    celulas = df['userLabel'].fillna('').str.findall(_RE_CELULA_RET) if 'userLabel' in df else []
    df = df.assign(celula=celulas).explode('celula').dropna(subset=['celula'])
    df['Portadora'] = df['celula'].str[0]
    df['Tecnologia'] = df['celula'].str[1]
    df['Sector'] = df['celula'].str[2]
    df = df[(df['Tecnologia'] == '4') & df['Portadora'].isin(PORTADORAS_LTE)]
    chave = ['Regional', 'UF', 'eNB', 'Sector']
    tilt = df.groupby(chave + ['Portadora'])['tilt'].max().unstack('Portadora')
    tilt = tilt.reindex(columns=list(PORTADORAS_LTE))
    tilt.columns = [f'Tilt_{p}' for p in PORTADORAS_LTE]
    tilt = tilt.reset_index()
    for c in tilt.columns[len(chave):]:
        tilt[c] = tilt[c].astype('Int64')
    tilt.insert(1, 'MUNICIPIO', _nome_municipio(tilt['UF']))
    return tilt


# ---------------------------------------------------------------------------
# 5G MOs
# ---------------------------------------------------------------------------

def address_ipv4(rede: Path) -> Optional[pd.DataFrame]:
    """3_Arquivos_Glob_parquet, AddressIPv4."""
    df = _ler(rede, 'AddressIPv4')
    if df is None:
        return None
    df = _no(df)
    df['UF'] = _uf(df['eNB'])
    df['IP_address'] = df['usedAddress'].str.extract(r'(?P<IP>[^/]+)', expand=True)['IP']
    df = _sem_colunas_vazias(df, 1)
    colunas = [c for c in df.columns if c not in ('UF', 'eNB', 'IP_address')]
    return df[colunas[:2] + ['UF', 'eNB', 'IP_address'] + colunas[2:]]


def common_beamforming(rede: Path, log) -> Optional[pd.DataFrame]:
    """6_MOs_5G, 5G_RET_CommonBeamforming."""
    df = _ler(rede, 'CommonBeamforming')
    if df is None:
        return None
    df = _no(df)
    df['UF'] = _uf(df['eNB'])
    df = df.rename(columns={'NRSectorCarrier': 'CELL'})
    df = _sem_colunas_vazias(df, 10, manter=('eNB', 'UF', 'MO', 'CELL')).copy()
    df['Regional'] = _regional(df['UF'])
    return _selecionar(df, COLUNAS_CBF, log, '5G_RET_CommonBeamforming')


def _ler_aba(rede: Path, mo: str) -> Optional[pd.DataFrame]:
    """Aba do MOs_5G: tipos inferidos como o notebook le o TXT de volta."""
    df = _ler(rede, mo, texto=False)
    if df is None:
        return None
    df = _no(df)
    df['UF'] = _uf(df['eNB'].astype(str))
    return df


def _aba_nrcellcu(rede: Path, gnbcucp: Optional[pd.DataFrame], log) -> Optional[pd.DataFrame]:
    cu = _ler_aba(rede, 'NRCellCU')
    if cu is None or gnbcucp is None:
        return None
    cu = _sem_colunas_vazias(cu, 100, manter=('eNB', 'UF', 'MO', 'nRCellCUId', 'cellLocalId'))
    cu = cu.drop_duplicates(subset=['eNB', 'nRCellCUId'])
    g = gnbcucp.reindex(columns=['eNB', 'pLMNId_mcc', 'pLMNId_mnc', 'gNBId']).rename(columns={'eNB': 'NR_Site'})
    cu = cu.drop(columns=['pLMNId_mcc', 'pLMNId_mnc', 'gNBId'], errors='ignore')
    j = cu.merge(g, left_on=['eNB'], right_on=['NR_Site'])
    j = j.dropna(subset=['pLMNId_mcc', 'pLMNId_mnc', 'gNBId', 'cellLocalId'])

    def inteiro(s):
        return pd.to_numeric(s, errors='coerce').astype('Int64').astype(str)
    j['CGI'] = inteiro(j['pLMNId_mcc']) + inteiro(j['pLMNId_mnc']) + '-' + inteiro(j['gNBId']) + '-' + inteiro(j['cellLocalId'])
    if 'nRFrequencyRef' in j:
        j['nRFrequency'] = j['nRFrequencyRef'].str.extract(r'(NRFrequency=\w+)', expand=True)[0].str.replace('NRFrequency=', '')
    return _selecionar(j, COLUNAS_NRCELLCU, log, 'MOs_5G/NRCellCU')


def _aba_simples(rede: Path, mo: str, colunas: list, minimo: Optional[int], dedup: list, log,
                 regional: bool = True) -> pd.DataFrame:
    """TermPointToAmf / TermPointToGNBDU / TermPointToGNBCUCP / NRSectorCarrier do 6_MOs_5G."""
    df = _ler_aba(rede, mo)
    if df is None:
        log(f'  {mo}: not in the Claro dump (empty sheet, same columns as Vivo)')
        return pd.DataFrame(columns=_nomes_lidos(colunas))
    if mo == 'NRSectorCarrier':
        df['NRSectorCarrier'] = df['nRSectorCarrierId']
    if minimo:
        df = _sem_colunas_vazias(df, minimo, manter=('eNB', 'UF', 'MO', *dedup))
    df = df.copy()
    if regional:
        df['Regional'] = _regional(df['UF'])
    out = _selecionar(df, colunas, log, f'MOs_5G/{mo}')
    if dedup:
        out = out.drop_duplicates(subset=['UF', 'eNB'] + dedup)
    return out


def mos_5g(rede: Path, mos: Path, log) -> dict:
    """6_MOs_5G, MOs_5G_W<sem>.xlsx: as 10 abas da Vivo, na mesma ordem."""
    gnbcucp = _ler_aba(rede, 'GNBCUCPFunction')
    abas = {}
    abas['NRCellCU'] = _aba_nrcellcu(rede, gnbcucp, log)

    du = _ler_aba(rede, 'NRCellDU')
    if du is not None:
        du = _sem_colunas_vazias(du, 100, manter=('eNB', 'UF', 'MO', 'nRCellDUId'))
        abas['NRCellDU'] = _com_indice(du.drop_duplicates(subset=['eNB', 'nRCellDUId']))

    if gnbcucp is not None:
        abas['GNBCUCPFunction'] = _selecionar(gnbcucp, COLUNAS_GNBCUCP, log, 'MOs_5G/GNBCUCPFunction')

    gnbdu = _ler_aba(rede, 'GNBDUFunction')
    if gnbdu is not None:
        gnbdu = _sem_colunas_vazias(gnbdu, 10, manter=('eNB', 'UF', 'MO', 'gNBId')).dropna(subset=['gNBId'])
        abas['GNBDUFunction'] = _selecionar(gnbdu, COLUNAS_GNBDU, log, 'MOs_5G/GNBDUFunction')

    # Alvo dos TermPoints: o "Process MOs" da Claro ja resolve pela regra da Claro
    # (atributos do external, nome do no alvo); a Vivo usa o mesmo conceito no notebook 6.
    for aba, arquivo, colunas in (('TermPointToENodeB', '5G_TermPointToENodeB', COLUNAS_TP_ENODEB),
                                  ('TermPointToGNB', '5G_TermPointToGNB', COLUNAS_TP_GNB)):
        df = _ler(mos, arquivo, texto=False)
        if df is None:
            log(f'  [WARN] {Path(mos) / (arquivo + ".txt")} not found: run "Process MOs" first ({aba} sheet empty)')
            df = pd.DataFrame(columns=colunas)
        abas[aba] = _selecionar(df, colunas, log, f'MOs_5G/{aba}')

    abas['TermPointToAmf'] = _aba_simples(rede, 'TermPointToAmf', COLUNAS_AMF, 100, ['termPointToAmfId'], log)
    abas['TermPointToGNBDU'] = _com_indice(
        _aba_simples(rede, 'TermPointToGNBDU', COLUNAS_TP_GNBDU, 100, ['termPointToGNBDUId'], log))
    abas['TermPointToGNBCUCP'] = _com_indice(
        _aba_simples(rede, 'TermPointToGNBCUCP', COLUNAS_TP_GNBCUCP, 100, ['termPointToGNBCUCPId'], log))
    abas['NRSectorCarrier'] = _com_indice(
        _aba_simples(rede, 'NRSectorCarrier', COLUNAS_NRSC, 100, [], log))
    ordem = ['NRCellCU', 'NRCellDU', 'GNBCUCPFunction', 'GNBDUFunction', 'TermPointToENodeB',
             'TermPointToGNB', 'TermPointToAmf', 'TermPointToGNBDU', 'TermPointToGNBCUCP', 'NRSectorCarrier']
    return {aba: abas[aba] for aba in ordem if abas.get(aba) is not None}


# ---------------------------------------------------------------------------
# Execucao
# ---------------------------------------------------------------------------

def semana_atual(data: Optional[datetime] = None) -> int:
    """Mesma numeracao dos notebooks da Vivo: %U + 1."""
    return int((data or datetime.now()).strftime('%U')) + 1


def gerar(pasta_txt, pasta_mos, pasta_relatorios, pasta_cadastro=None, semana: Optional[int] = None,
          log=print) -> list:
    """Grava as pastas LTE/LTE MOs e 5G/5G MOs. Devolve os arquivos gravados."""
    rede, mos, relatorios = Path(pasta_txt), Path(pasta_mos), Path(pasta_relatorios)
    cadastro = Path(pasta_cadastro) if pasta_cadastro else None
    rc.exige_pasta_claro(relatorios)
    if not rede.is_dir():
        raise FileNotFoundError(f'network TXT folder not found: {rede}')
    semana = semana or semana_atual()
    lte_dir, nr_dir = relatorios / 'LTE' / 'LTE MOs', relatorios / '5G' / '5G MOs'
    gravados = []

    def grava(df, nome, pasta, **kwargs):
        if df is None:
            log(f'  [WARN] {nome}: the MO is not in {rede} (skipped)')
            return
        destino = pasta / nome
        _gravar(df, destino, log, **kwargs)
        gravados.append(destino)

    log(f'Week {semana}: {lte_dir}')
    grava(ret_sub_unit(rede), 'RetSubUnit.csv', lte_dir, encoding='ISO-8859-1', index=None)
    grava(term_point_to_mme(rede), 'TermPointToMme.csv', lte_dir)
    grava(sector_carrier(rede), 'SectorCarrier.csv', lte_dir, encoding='ISO-8859-1', index=None)
    grava(cell_sleep_function(rede), 'CellSleepFunction.csv', lte_dir, index=None)
    grava(enodeb_function(rede, log), f'ENodeBFunction_{semana}.csv', lte_dir, encoding='ISO-8859-1')
    inventario = eutrancell_tdd_fdd(rede, cadastro, log)
    grava(dt_info_lte(inventario), f'DT_Info_LTE_{semana}.csv', lte_dir, encoding='ISO-8859-1',
          index=None, errors='replace')
    grava(tilt_setor_lte(rede), 'tilt_setor_LTE.csv', lte_dir, index=None)
    grava(inventario, 'EUtranCell_TDD_FDD.csv', lte_dir, encoding='ISO-8859-1', index=None, errors='replace')

    log(f'Week {semana}: {nr_dir}')
    grava(address_ipv4(rede), 'AddressIPv4.csv', nr_dir, index=None)
    grava(common_beamforming(rede, log), '5G_RET_CommonBeamforming.csv', nr_dir, index=None)
    abas = mos_5g(rede, mos, log)
    grava(abas or None, f'MOs_5G_W{semana}.xlsx', nr_dir)
    return gravados


def _main(argv: list) -> int:
    semana = None
    if '--semana' in argv:
        i = argv.index('--semana')
        semana = int(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    if len(argv) < 3:
        print('usage: python relatorios_mos_claro.py <pasta_txt> <pasta_mos> <pasta_relatorios> '
              '[pasta_cadastro] [--semana N]')
        return 2
    cadastro = argv[3] if len(argv) > 3 and argv[3] else None
    try:
        gravados = gerar(argv[0], argv[1], argv[2], cadastro, semana)
    except (ValueError, FileNotFoundError, PermissionError) as e:
        print(f'ERROR: {e}')
        return 1
    print(f'LTE MOs / 5G MOs: {len(gravados)} files.')
    return 0


if __name__ == '__main__':
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, 'reconfigure'):
            _stream.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(_main(sys.argv[1:]))
