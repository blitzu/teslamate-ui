"""Profiler: flux live Fleet Telemetry (200+ semnale, pe sesiuni scurte). Mutat din server.py (B6); numele de server se rezolva prin S la fiecare apel."""
import collections
import datetime as dt
import json
import os
import queue
import random
import re
import threading
import time
from core.files import jload, jsave
from core.logutil import log

ctx = None


PF_ALL = ['Unknown', 'DriveRail', 'ChargeState', 'BmsFullchargecomplete', 'VehicleSpeed', 'Odometer', 'PackVoltage', 'PackCurrent', 'Soc', 'DCDCEnable', 'Gear', 'IsolationResistance', 'PedalPosition', 'BrakePedal', 'DiStateR', 'DiHeatsinkTR', 'DiAxleSpeedR', 'DiTorquemotor', 'DiStatorTempR', 'DiVBatR', 'DiMotorCurrentR', 'Location', 'GpsState', 'GpsHeading', 'NumBrickVoltageMax', 'BrickVoltageMax', 'NumBrickVoltageMin', 'BrickVoltageMin', 'NumModuleTempMax', 'ModuleTempMax', 'NumModuleTempMin', 'ModuleTempMin', 'RatedRange', 'Hvil', 'DCChargingEnergyIn', 'DCChargingPower', 'ACChargingEnergyIn', 'ACChargingPower', 'ChargeLimitSoc', 'FastChargerPresent', 'EstBatteryRange', 'IdealBatteryRange', 'BatteryLevel', 'TimeToFullCharge', 'ScheduledChargingStartTime', 'ScheduledChargingPending', 'ScheduledDepartureTime', 'PreconditioningEnabled', 'ScheduledChargingMode', 'ChargeAmps', 'ChargeEnableRequest', 'ChargerPhases', 'ChargePortColdWeatherMode', 'ChargeCurrentRequest', 'ChargeCurrentRequestMax', 'BatteryHeaterOn', 'NotEnoughPowerToHeat', 'SuperchargerSessionTripPlanner', 'DoorState', 'Locked', 'FdWindow', 'FpWindow', 'RdWindow', 'RpWindow', 'VehicleName', 'SentryMode', 'SpeedLimitMode', 'CurrentLimitMph', 'Version', 'TpmsPressureFl', 'TpmsPressureFr', 'TpmsPressureRl', 'TpmsPressureRr', 'SemitruckTpmsPressureRe1L0', 'SemitruckTpmsPressureRe1L1', 'SemitruckTpmsPressureRe1R0', 'SemitruckTpmsPressureRe1R1', 'SemitruckTpmsPressureRe2L0', 'SemitruckTpmsPressureRe2L1', 'SemitruckTpmsPressureRe2R0', 'SemitruckTpmsPressureRe2R1', 'TpmsLastSeenPressureTimeFl', 'TpmsLastSeenPressureTimeFr', 'TpmsLastSeenPressureTimeRl', 'TpmsLastSeenPressureTimeRr', 'InsideTemp', 'OutsideTemp', 'SeatHeaterLeft', 'SeatHeaterRight', 'SeatHeaterRearLeft', 'SeatHeaterRearRight', 'SeatHeaterRearCenter', 'AutoSeatClimateLeft', 'AutoSeatClimateRight', 'DriverSeatBelt', 'PassengerSeatBelt', 'DriverSeatOccupied', 'SemitruckPassengerSeatFoldPosition', 'LateralAcceleration', 'LongitudinalAcceleration', 'Deprecated_2', 'CruiseSetSpeed', 'LifetimeEnergyUsed', 'LifetimeEnergyUsedDrive', 'SemitruckTractorParkBrakeStatus', 'SemitruckTrailerParkBrakeStatus', 'BrakePedalPos', 'RouteLastUpdated', 'RouteLine', 'MilesToArrival', 'MinutesToArrival', 'OriginLocation', 'DestinationLocation', 'CarType', 'Trim', 'ExteriorColor', 'RoofColor', 'ChargePort', 'ChargePortLatch', 'Experimental_1', 'Experimental_2', 'Experimental_3', 'Experimental_4', 'GuestModeEnabled', 'PinToDriveEnabled', 'PairedPhoneKeyAndKeyFobQty', 'CruiseFollowDistance', 'AutomaticBlindSpotCamera', 'BlindSpotCollisionWarningChime', 'SpeedLimitWarning', 'ForwardCollisionWarning', 'LaneDepartureAvoidance', 'EmergencyLaneDepartureAvoidance', 'AutomaticEmergencyBrakingOff', 'LifetimeEnergyGainedRegen', 'DiStateF', 'DiStateREL', 'DiStateRER', 'DiHeatsinkTF', 'DiHeatsinkTREL', 'DiHeatsinkTRER', 'DiAxleSpeedF', 'DiAxleSpeedREL', 'DiAxleSpeedRER', 'DiSlaveTorqueCmd', 'DiTorqueActualR', 'DiTorqueActualF', 'DiTorqueActualREL', 'DiTorqueActualRER', 'DiStatorTempF', 'DiStatorTempREL', 'DiStatorTempRER', 'DiVBatF', 'DiVBatREL', 'DiVBatRER', 'DiMotorCurrentF', 'DiMotorCurrentREL', 'DiMotorCurrentRER', 'EnergyRemaining', 'ServiceMode', 'BMSState', 'GuestModeMobileAccessState', 'Deprecated_1', 'DestinationName', 'DiInverterTR', 'DiInverterTF', 'DiInverterTREL', 'DiInverterTRER', 'Experimental_5', 'Experimental_6', 'Experimental_7', 'Experimental_8', 'Experimental_9', 'Experimental_10', 'Experimental_11', 'Experimental_12', 'Experimental_13', 'Experimental_14', 'Experimental_15', 'DetailedChargeState', 'CabinOverheatProtectionMode', 'CabinOverheatProtectionTemperatureLimit', 'CenterDisplay', 'ChargePortDoorOpen', 'ChargerVoltage', 'ChargingCableType', 'ClimateKeeperMode', 'DefrostForPreconditioning', 'DefrostMode', 'EfficiencyPackage', 'EstimatedHoursToChargeTermination', 'EuropeVehicle', 'ExpectedEnergyPercentAtTripArrival', 'FastChargerType', 'HomelinkDeviceCount', 'HomelinkNearby', 'HvacACEnabled', 'HvacAutoMode', 'HvacFanSpeed', 'HvacFanStatus', 'HvacLeftTemperatureRequest', 'HvacPower', 'HvacRightTemperatureRequest', 'HvacSteeringWheelHeatAuto', 'HvacSteeringWheelHeatLevel', 'OffroadLightbarPresent', 'PowershareHoursLeft', 'PowershareInstantaneousPowerKW', 'PowershareStatus', 'PowershareStopReason', 'PowershareType', 'RearDisplayHvacEnabled', 'RearSeatHeaters', 'RemoteStartEnabled', 'RightHandDrive', 'RouteTrafficMinutesDelay', 'SoftwareUpdateDownloadPercentComplete', 'SoftwareUpdateExpectedDurationMinutes', 'SoftwareUpdateInstallationPercentComplete', 'SoftwareUpdateScheduledStartTime', 'SoftwareUpdateVersion', 'TonneauOpenPercent', 'TonneauPosition', 'TonneauTentMode', 'TpmsHardWarnings', 'TpmsSoftWarnings', 'ValetModeEnabled', 'WheelType', 'WiperHeatEnabled', 'LocatedAtHome', 'LocatedAtWork', 'LocatedAtFavorite', 'SettingDistanceUnit', 'SettingTemperatureUnit', 'Setting24HourTime', 'SettingTirePressureUnit', 'SettingChargeUnit', 'ClimateSeatCoolingFrontLeft', 'ClimateSeatCoolingFrontRight', 'LightsHazardsActive', 'LightsTurnSignal', 'LightsHighBeams', 'MediaPlaybackStatus', 'MediaPlaybackSource', 'MediaAudioVolume', 'MediaNowPlayingDuration', 'MediaNowPlayingElapsed', 'MediaNowPlayingArtist', 'MediaNowPlayingTitle', 'MediaNowPlayingAlbum', 'MediaNowPlayingStation', 'MediaAudioVolumeIncrement', 'MediaAudioVolumeMax', 'SunroofInstalled', 'SeatVentEnabled', 'RearDefrostEnabled', 'ChargeRateMilePerHour', 'Deprecated_3', 'MilesSinceReset', 'SelfDrivingMilesSinceReset', 'GpsAccuracyMeters', 'LifetimeEnergyChargedKwh', 'BrickSocMinPercent', 'NominalFullPackEnergyKwh', 'GradeEstimatePercent', 'MaxSpeedToReachDestinationMph', 'SoftwareUpdateAvailable', 'SoftwareUpdateInProgress', 'RemoteStartActive', 'SemiCruiseSpeedLimitMph', 'Cabin12vPortKeepOn', 'Cabin48vPortKeepOn']
PF_EXCLUDE = re.compile(r'^(Unknown|Experimental_|Deprecated_|Semitruck|Tonneau|Powershare|OffroadLightbar|Cabin12v|Cabin48v|SemiCruise|SuperchargerSessionTripPlanner)')
PF_CATS = [
    ('perf', re.compile(r'^(VehicleSpeed|Odometer|PedalPosition|BrakePedal|BrakePedalPos|Gear|Di[A-Z]\w*|LateralAcceleration|LongitudinalAcceleration|CruiseSetSpeed|CruiseFollowDistance|LifetimeEnergyUsed\w*|LifetimeEnergyGainedRegen|DriveRail|IsolationResistance|DCDCEnable|GradeEstimatePercent|SelfDrivingMilesSinceReset|MilesSinceReset|Hvil|EnergyRemaining)$')),
    ('charge', re.compile(r'(Charg|^Soc$|BatteryLevel|Brick|Module|BatteryHeater|NotEnough|Bms|^Pack|EstBattery|IdealBattery|RatedRange|NominalFull|TimeToFull|Scheduled|Preconditioning|FastCharger|EstimatedHoursToCharge|^DC|^AC)')),
    ('climate', re.compile(r'(Hvac|SeatHeater|SeatClimate|ClimateKeeper|CabinOverheat|Defrost|InsideTemp|OutsideTemp|SeatVent|ClimateSeatCooling|RearSeatHeaters|WiperHeat|RearDisplayHvac)')),
    ('body', re.compile(r'(Door|Locked|Window|ChargePort|Light|Sunroof|CenterDisplay|RemoteStart|Homelink|VehicleName|CarType|Trim|ExteriorColor|RoofColor|WheelType|EfficiencyPackage|RightHandDrive|EuropeVehicle|Version|Setting)')),
    ('safety', re.compile(r'(SentryMode|SeatBelt|SeatOccupied|Tpms|Collision|LaneDeparture|BlindSpot|AutomaticEmergency|SpeedLimit|CurrentLimit|GuestMode|PinToDrive|PairedPhone|ServiceMode|SoftwareUpdate|ValetMode)')),
    ('nav', re.compile(r'(Location|Gps|Route|Destination|ToArrival|Media|ExpectedEnergyPercent|MaxSpeedToReach|LocatedAt|Origin)')),
]
PF_PROFILES = {
    'performance': dict(ro='Performanță și condus', en='Performance & driving', cats=['perf']),
    'charging': dict(ro='Încărcare și baterie', en='Charging & battery', cats=['charge']),
    'climate': dict(ro='Climă', en='Climate', cats=['climate']),
    'body': dict(ro='Caroserie și lumini', en='Body & lighting', cats=['body']),
    'safety': dict(ro='Siguranță și securitate', en='Safety & security', cats=['safety']),
    'nav': dict(ro='Navigație și media', en='Navigation & media', cats=['nav']),
    'turbo': dict(ro='Turbo (tot)', en='Turbo (everything)', cats=['perf', 'charge', 'climate', 'body', 'safety', 'nav', 'other']),
}
MILES = {'VehicleSpeed', 'Odometer', 'RatedRange', 'IdealBatteryRange', 'EstBatteryRange', 'MilesSinceReset', 'SelfDrivingMilesSinceReset', 'MilesToArrival', 'CruiseSetSpeed',
         'CurrentLimitMph', 'ChargeRateMilePerHour', 'MaxSpeedToReachDestinationMph'}


def pf_cat(name):
    for c, rx in PF_CATS:
        if rx.search(name):
            return c
    return 'other'


def pf_unit(name):
    if name in MILES:
        return 'km/h' if name in ('VehicleSpeed', 'CruiseSetSpeed', 'CurrentLimitMph', 'MaxSpeedToReachDestinationMph', 'ChargeRateMilePerHour') else 'km'
    for rx, u in ((r'Temp|Heatsink', '°C'), (r'Voltage|VBat', 'V'), (r'Current|Amps', 'A'), (r'Pressure', 'bar'), (r'Kwh|EnergyIn|EnergyUsed|EnergyGained|EnergyRemaining', 'kWh'),
                  (r'Percent|^Soc$|BatteryLevel|ChargeLimitSoc|SocMin', '%'), (r'Power', 'kW'), (r'Acceleration', 'm/s²'), (r'Torque', 'Nm'), (r'Heading', '°'), (r'Resistance', 'kΩ'), (r'Minutes', 'min')):
        if re.search(rx, name):
            return u
    return ''


PF_META = {n: dict(cat=pf_cat(n), unit=pf_unit(n), miles=n in MILES) for n in PF_ALL if not PF_EXCLUDE.search(n)}
PF = dict(values={}, hist={}, log=collections.deque(maxlen=300000), session=None, clients=set(), lock=threading.Lock(), last_rx=0.0, sim=False, conn=None, diag=(0, None))
PFILE = ''                                         # se stabileste in init(): S.DATA_DIR + '/profiler.json'


def pf_fields(profile):
    cats = PF_PROFILES[profile]['cats']
    return [n for n, m in PF_META.items() if m['cat'] in cats]


def pf_norm(v):
    """Valoare decodata din record -> (numar | text). Obiecte cu un singur camp se aplatizeaza (ex. SentryMode)."""
    if isinstance(v, dict):
        if len(v) == 1:
            v = next(iter(v.values()))                                   # {"booleanValue": true} / {"doorValue": {...}} -> continutul
        if isinstance(v, dict):
            return {k: (round(x, 6) if isinstance(x, float) else x) for k, x in v.items()}
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return round(v, 4) if isinstance(v, float) else v
    return str(v)


TEL_VIN_CAR = {}                                                   # VIN -> id masina (retinut: nu interogam baza la fiecare inregistrare)
TEL_WINDOWS = {}                                                  # (masina, camp) -> inchis? (pentru "un geam e deschis" = oricare dintre cele 4)
BTEMP = {}                      # masina -> dict(min, max, at): ultima temperatura a modulelor bateriei primita prin telemetrie (TeslaMate nu o are)
BTFILE = ''                     # se stabileste in init(): DATA_DIR + '/battery_temp.json' (ultima valoare ramane si dupa repornire)


def tel_temps(car, updates):
    """ModuleTempMin / ModuleTempMax (°C) -> BTEMP + aplicatie. Masina le trimite doar cand se schimba, deci `at` = momentul ultimei citiri primite."""
    new = {}
    for k, v in updates:
        if k not in ('ModuleTempMin', 'ModuleTempMax') or isinstance(v, bool):
            continue
        try:
            x = float(v)
        except (TypeError, ValueError):                           # "<invalid>" cand masina nu are inca valoarea
            continue
        if -50 <= x <= 100:                                       # respinge si NaN / valori imposibile
            new['min' if k == 'ModuleTempMin' else 'max'] = round(x, 1)
    if not new:
        return
    BTEMP[car] = dict(BTEMP.get(car, {}), **new, at=int(time.time()))
    try:
        jsave(BTFILE, {str(c): v for c, v in BTEMP.items()})
    except Exception as e:  # noqa
        log('temperatura bateriei, salvare:', e, flush=True)
    ctx.broadcast({'car': car, 'k': 'batt_temp', 'v': BTEMP[car]})


def tel_live(vin, updates):
    """Campurile de inchideri/incuietori trimise de masina prin Fleet Telemetry (DoorState, Locked, *Window) -> starea live, pe acelasi drum ca MQTT.
    Masina le trimite singura, oriunde ar fi si cat ar dormi TeslaMate (care atunci nu o mai intreaba)."""
    car = TEL_VIN_CAR.get(vin)
    if car is None:
        car = next((c for c in list(ctx.LIVE) if ctx.vin_for(c) == vin), None) if vin else (next(iter(ctx.LIVE), None) if len(ctx.LIVE) == 1 else None)
        if car is None:
            return
        if vin:
            TEL_VIN_CAR[vin] = car
    tel_temps(car, updates)
    norm = lambda s: str(s).lower().replace('_', '')
    for k, v in updates:
        if k == 'Locked' and isinstance(v, bool):
            ctx.live_apply(car, 'locked', v)
        elif k == 'DoorState' and isinstance(v, dict):
            d = {norm(a): b for a, b in v.items() if isinstance(b, bool)}
            doors = [d[x] for x in ('driverfront', 'driverrear', 'passengerfront', 'passengerrear') if x in d]
            if doors:
                ctx.live_apply(car, 'doors_open', any(doors))
            if 'trunkfront' in d:
                ctx.live_apply(car, 'frunk_open', d['trunkfront'])
            if 'trunkrear' in d:
                ctx.live_apply(car, 'trunk_open', d['trunkrear'])
        elif k in ('FdWindow', 'FpWindow', 'RdWindow', 'RpWindow') and isinstance(v, str):
            s = norm(v)
            if 'unknown' in s:
                continue
            TEL_WINDOWS[(car, k)] = 'closed' in s
            if all((car, w) in TEL_WINDOWS for w in ('FdWindow', 'FpWindow', 'RdWindow', 'RpWindow')):
                ctx.live_apply(car, 'windows_open', not all(TEL_WINDOWS[(car, w)] for w in ('FdWindow', 'FpWindow', 'RdWindow', 'RpWindow')))


TEL_LIVE_FIELDS = ('DoorState', 'Locked', 'FdWindow', 'FpWindow', 'RdWindow', 'RpWindow', 'ModuleTempMin', 'ModuleTempMax')


def pf_ingest(records):
    now = time.time()
    batch = {}
    tel = {}
    with PF['lock']:
        for rec in records[:200]:
            if isinstance(rec, dict) and isinstance(rec.get('conn'), dict):
                PF['conn'] = dict(status=rec['conn'].get('Status'), net=rec['conn'].get('NetworkInterface'), at=now)
                continue
            d = rec.get('data') if isinstance(rec, dict) else None
            if not isinstance(d, dict):
                continue
            for k, v in d.items():
                if k in ('CreatedAt', 'IsResend', 'Vin') or k not in PF_META:
                    continue
                v = pf_norm(v)
                if k in TEL_LIVE_FIELDS:
                    tel.setdefault(str(d.get('Vin') or ''), []).append((k, v))
                if PF_META[k]['miles'] and isinstance(v, (int, float)):
                    v = round(v * 1.609344, 2)
                PF['values'][k] = (v, now)
                batch[k] = v
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    h = PF['hist'].setdefault(k, [])
                    h.append((now, v))
                    del h[:-600]
                if PF['session']:
                    PF['log'].append((now, k, v))                # deque cu maxlen: taierea e O(1)
        PF['last_rx'] = now
    for vin, ups in tel.items():
        try:
            tel_live(vin, ups)
        except Exception as e:  # noqa
            log('telemetrie -> live:', e, flush=True)
    if batch:
        pf_broadcast(dict(t=now, d=batch))


def pf_broadcast(msg):
    for q_ in list(PF['clients']):
        try:
            q_.put_nowait(msg)
        except queue.Full:
            pass


def pf_status():
    se = PF['session']
    return dict(active=bool(se), session=se, last_rx=PF['last_rx'], conn=PF['conn'], sim=PF['sim'], fields=len(PF_META),
                profiles={k: dict(ro=v['ro'], en=v['en'], count=len(pf_fields(k))) for k, v in PF_PROFILES.items()})


def pf_session_load():
    PF['session'] = (jload(PFILE, {}) or {}).get('session')


def pf_session_save():
    try:
        jsave(PFILE, dict(session=PF['session']))
    except Exception as e:  # noqa
        log('profiler save:', e, flush=True)


def pf_cfg_get(vin):
    c, r = ctx.vehicle_call(vin, 'fleet_telemetry_config', method='GET')
    resp = r.get('response') or {}
    return (resp.get('config') if c == 200 else None), resp, c


def pf_cfg_post(vin, cfg):
    cfg = {k: v for k, v in cfg.items() if k not in ('iss', 'aud')}
    c, r = ctx.http(ctx.FL['proxy'] + '/api/1/vehicles/fleet_telemetry_config', {'config': cfg, 'vins': [vin]}, headers={'Authorization': 'Bearer ' + ctx.access_token()}, ctx=ctx.proxy_ctx(), timeout=40)
    resp = r.get('response') or {}
    ok = c == 200 and resp.get('updated_vehicles', 0) >= 1
    return ok, (resp.get('skipped_vehicles') or r.get('error') or r.get('raw') or resp or r)


def pf_post_safe(vin, cfg, base):
    """Trimite configuratia; daca apelul expira/esueaza (nu stim daca Tesla a aplicat-o), incearca sa readuca configuratia de baza."""
    try:
        return pf_cfg_post(vin, cfg)
    except Exception as e:  # noqa
        try:
            pf_cfg_post(vin, base)
        except Exception as e2:  # noqa
            log('profiler: revenirea dupa eroare a esuat:', e2, flush=True)
        raise RuntimeError('Tesla nu a răspuns la timp (%s); am încercat să revin la configurația de bază.' % e)


def pf_start(car, profile, minutes):
    if profile not in PF_PROFILES:
        raise ValueError('profil necunoscut')
    minutes = int(max(1, min(minutes, 30)))
    if PF['session']:
        raise RuntimeError('Există deja o sesiune activă — oprește-o mai întâi.')
    if not (PF['sim'] or ctx.DEMO_ONLY):
        hc = ctx.has_cars()
        if hc is None:
            raise RuntimeError('Baza de date TeslaMate nu răspunde — nu pornesc profilerul.')
        if not hc:
            PF['sim'] = True
    names = pf_fields(profile)
    if PF['sim'] or ctx.DEMO_ONLY:
        PF['session'] = dict(profile=profile, started=time.time(), until=time.time() + minutes * 60, fields=len(names), sim=True)
        PF['values'].clear(); PF['hist'].clear(); PF['log'].clear()
        threading.Thread(target=pf_simulate, args=(profile,), daemon=True).start()
        pf_broadcast(dict(status=pf_status()))
        return dict(ok=True, sim=True, fields=len(names))
    vin = ctx.vin_for(car)
    if not vin:
        raise RuntimeError('Nu există VIN în TeslaMate.')
    base, resp, code = pf_cfg_get(vin)
    if not base:
        raise RuntimeError('Nu pot citi configurația de telemetrie a mașinii (%s). Telemetria trebuie configurată întâi (hostname/ca).' % code)
    prof_like = sum(1 for f in ((base or {}).get('fields') or {}).values() if isinstance(f, dict) and f.get('interval_seconds') == 1) >= 40
    have_base = os.path.exists(ctx.DATA_DIR + '/profiler_base.json')
    if prof_like and not have_base:
        raise RuntimeError('Mașina pare să fie încă pe configurația profilerului, iar configurația de bază (Sentry) nu mai există. Nu pornesc o sesiune nouă: restabilește telemetria din serverul de telemetrie.')
    if not (prof_like and have_base):                  # daca masina e inca pe config. de profiler dintr-o sesiune nerestaurata, pastram baza veche
        try:
            jsave(ctx.DATA_DIR + '/profiler_base.json', base)    # configuratia de dinainte (Sentry), la care se revine la oprire
        except Exception as e:  # noqa
            log('profiler base save:', e, flush=True)
    fields = {n: {'interval_seconds': 1} for n in names}
    fields['SentryMode'] = {'interval_seconds': 1}                      # alerta Sentry ramane activa
    dropped = []
    for _ in range(80):                     # Tesla refuza campurile problematice pe rand: corectam automat (delta minim / scope lipsa / camp neacceptat)
        ok, info = pf_post_safe(vin, dict(base, fields=fields), base)
        if ok:
            break
        msg = info if isinstance(info, str) else json.dumps(info)
        m = re.match(r'^"?(\w+) requires minimum delta', msg)
        if m and m.group(1) in fields:
            fields[m.group(1)]['minimum_delta'] = 1
            continue
        if 'missing scopes vehicle_location' in msg:
            loc = [n for n in fields if re.search(r'Location|Gps|Route|Destination|Origin|LocatedAt|GradeEstimate|MinutesToArrival|MilesToArrival', n)]
            if loc:
                for n in loc:
                    fields.pop(n)
                dropped += loc
                continue
        m = re.match(r'^"?(\w+) (is not|not supported|unsupported|invalid)', msg)
        if m and m.group(1) in fields and m.group(1) != 'SentryMode':
            fields.pop(m.group(1))
            dropped.append(m.group(1))
            continue
        raise RuntimeError('Tesla a refuzat configurația: %s' % msg[:400])
    else:
        raise RuntimeError('Tesla a refuzat configurația (prea multe corecturi).')
    asleep = ctx.LIVE.get(car, {}).get('state') in ('asleep', 'offline', None)
    PF['session'] = dict(profile=profile, started=time.time(), until=time.time() + minutes * 60, fields=len(fields), vin_tail=vin[-4:], dropped=dropped[:60], waking=asleep)
    if asleep:                                  # masina adormita nu aplica configuratia si nu trimite nimic: o trezim (BLE sau Fleet), ca Tessie
        def wake():
            try:
                ctx.run_command(car, 'wake')
            except Exception as e:  # noqa
                log('profiler wake:', e, flush=True)
            if PF['session']:
                PF['session']['waking'] = False
        threading.Thread(target=wake, daemon=True).start()
    PF['values'].clear(); PF['hist'].clear(); PF['log'].clear()
    pf_session_save()
    pf_broadcast(dict(status=pf_status()))
    return dict(ok=True, fields=len(fields))


def pf_stop(car=1, reason='', force=False):
    se = PF['session']
    if not se:
        return dict(ok=True, was_active=False)
    if force and not se.get('sim'):                    # iesire de urgenta cand restaurarea nu reuseste: inchide sesiunea FARA sa mai atinga masina
        PF['session'] = None
        pf_session_save()
        pf_broadcast(dict(status=pf_status()))
        return dict(ok=True, was_active=True, warning='Sesiunea a fost închisă fără să restabilesc configurația mașinii. Verifică telemetria (Sentry) din serverul de telemetrie.')
    err = ''
    if not se.get('sim'):
        try:
            vin = ctx.vin_for(car)
            base = jload(ctx.DATA_DIR + '/profiler_base.json', None)
            if not base:
                raise RuntimeError('lipseste configuratia de baza a telemetriei (profiler_base.json)')
            ok, info = pf_cfg_post(vin, base)
            if not ok:
                err = 'Revenirea la configurația Sentry a eșuat: %s' % json.dumps(info)[:300]
        except Exception as e:  # noqa
            err = 'Revenirea la configurația Sentry a eșuat: %s' % e
    if not err:
        PF['session'] = None
        pf_session_save()
    PF['sim'] = False if not ctx.DEMO_ONLY and ctx.has_cars() else PF['sim']
    pf_broadcast(dict(status=pf_status()))
    return dict(ok=not err, reason=err, was_active=True)


def pf_watch():
    """Opreste automat sesiunea la expirare (si readuce configuratia Sentry). Daca restaurarea esueaza, reincearca cu pauze tot mai mari (max. 30 min)."""
    fails, nxt = 0, 0.0
    while True:
        time.sleep(15)
        try:
            se = PF['session']
            if not se:
                fails, nxt = 0, 0.0
            elif time.time() > se['until'] and time.time() >= nxt:
                log('profiler: auto-stop', flush=True)
                r = pf_stop(1, 'timp expirat')
                if r.get('ok'):
                    fails, nxt = 0, 0.0
                else:
                    fails += 1
                    nxt = time.time() + min(1800, 30 * 2 ** fails)
                    if PF['session']:
                        PF['session']['stop_fails'] = fails
                    log('profiler: auto-stop esuat (%d): %s' % (fails, r.get('reason')), flush=True)
        except Exception as e:  # noqa
            log('profiler watch:', e, flush=True)


def pf_simulate(profile):
    """Date fictive pentru demo / fara masina: mers aleator pe campurile profilului."""
    r = random.Random(11)
    names = pf_fields(profile)
    state = {n: r.uniform(20, 80) for n in names}
    while PF['session'] and PF['session'].get('sim'):
        recs = {}
        for n in names:
            m = PF_META[n]
            state[n] += r.uniform(-1.2, 1.2)
            recs[n] = (round(state[n], 2) if m['unit'] else ('Armed' if r.random() > .5 else 'Off')) if not m['unit'] == '' or n.endswith('State') else r.choice(['On', 'Off', 'Idle'])
        pf_ingest([dict(data=recs)])
        time.sleep(1)


def pf_csv():
    import io, csv
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(['time_utc', 'field', 'value'])
    for t, k, v in PF['log']:
        w.writerow([dt.datetime.utcfromtimestamp(t).isoformat(timespec='milliseconds'), k, v])
    return out.getvalue()


EXPORTS = ['BTEMP', 'MILES', 'PF', 'PFILE', 'PF_ALL', 'PF_CATS', 'PF_EXCLUDE', 'PF_META', 'PF_PROFILES', 'TEL_LIVE_FIELDS', 'TEL_VIN_CAR', 'TEL_WINDOWS', 'pf_broadcast', 'pf_cat', 'pf_cfg_get', 'pf_cfg_post', 'pf_csv', 'pf_fields', 'pf_ingest', 'pf_norm', 'pf_post_safe', 'pf_session_load', 'pf_session_save', 'pf_simulate', 'pf_start', 'pf_status', 'pf_stop', 'pf_unit', 'pf_watch', 'tel_live']


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('DATA_DIR', 'DEMO_ONLY', 'FL', 'LIVE', 'access_token', 'broadcast', 'has_cars', 'http', 'live_apply', 'proxy_ctx', 'run_command',
    'vehicle_call', 'vin_for',)
PROVIDES = ()
# --- /dependente ---


def init(ctx_):
    global ctx
    ctx = ctx_
    global PFILE, BTFILE
    PFILE = ctx.DATA_DIR + '/profiler.json'
    BTFILE = ctx.DATA_DIR + '/battery_temp.json'
    BTEMP.clear()
    BTEMP.update({int(k): v for k, v in (jload(BTFILE, {}) or {}).items() if str(k).isdigit() and isinstance(v, dict)})
    for n in EXPORTS:
        setattr(ctx, n, globals()[n])
    pf_session_load()
