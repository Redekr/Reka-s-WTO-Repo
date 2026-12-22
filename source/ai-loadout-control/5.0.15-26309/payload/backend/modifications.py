"""Local module rights and research. Native equipment application is separate."""
import json
import math
import copy
from pathlib import Path
from dynamic_battle_ratings import DATA as DYNAMIC_BR
from catalog_data import modifications
from weapon_entitlements import DATA as WEAPON_ENTITLEMENTS

DATA = modifications(Path(__file__).resolve().parents[1] / 'data')['units']
for unit, rating_rules in DYNAMIC_BR.items():
    if unit not in DATA:
        continue
    economy = rating_rules.get('purchaseEconomy')
    if economy is not None:
        DATA[unit]['modules'] = economy['modules']
        DATA[unit]['tierRequiredPurchases'] = economy['tierRequiredPurchases']
    else:
        for name, definition in rating_rules.get('moduleDefinitions', {}).items():
            DATA[unit]['modules'].setdefault(name, definition)
for unit, rules in WEAPON_ENTITLEMENTS.items():
    if unit in DATA:
        for name, definition in rules.get('requiredModDefinitions', {}).items():
            DATA[unit]['modules'].setdefault(name, definition)
TALISMAN='premExpMul'
DISTINCTION='allowPremDecals'
# The native aircraft's weapon effects define this equipment group. The
# separate economy catalog records prerequisites but omits mount groups.
MOUNT_GROUPS = {'yak-9ut': {'yak9ut_n37_mod': 'motor_cannon', 'yak9ut_ns45_mod': 'motor_cannon'}}


def has_talisman(profile,unit):
    """Original zero-price built-in talisman, or an explicitly purchased one.

    Do not confuse fullModsIncluded with this permanent research modifier.
    Buying every performance modification never grants a paid talisman.
    """
    if unit not in profile.get('ownedUnits',[]):return False
    definition=DATA.get(unit,{}).get('modules',{}).get(TALISMAN)
    if definition is None:return False
    price=definition.get('costGold')
    if type(price) is not int or price<0:return False
    if price==0 and definition.get('value',0)==0:return True
    return TALISMAN in profile.get('modifications',{}).get(unit,{}).get('owned',[])

def performance(name, definition):
    return (definition.get('tier',0)>0 and definition.get('modClass') not in ('premium','expendable')
            and name!='premExpMul' and not definition.get('costGold'))

def requirements(definition):
    value=definition.get('reqModification',[])
    return [value] if isinstance(value,str) else value


def required_weapon_modules(unit):
    """Modules named by native weapon presets, including hidden free modules."""
    rules = WEAPON_ENTITLEMENTS.get(unit) or {}
    required = set()
    for preset in (rules.get('presets') or {}).values():
        if isinstance(preset, list):
            required.update(name for name in preset if isinstance(name, str))
    for choices in (rules.get('slots') or {}).values():
        for choice in (choices or {}).values():
            if isinstance(choice, (list, tuple)) and len(choice) > 1 and isinstance(choice[1], list):
                required.update(name for name in choice[1] if isinstance(name, str))
    return required


def grant_hidden_weapon_modules(s, unit, defs):
    """Native hidden zero-cost prerequisites (e.g. ship_torpedoes) are implicit."""
    for name in required_weapon_modules(unit):
        definition = defs.get(name)
        if definition is None or not definition.get('isHidden', False):
            continue
        if definition.get('reqExp', 0) or definition.get('value', 0) or definition.get('costGold', 0):
            continue
        if name not in s['owned']:
            s['owned'].append(name)
        if name not in s['enabled']:
            s['enabled'].append(name)


def _mount_modules(equipment, unit, modules=()):
    names = [*equipment['enabled'], *modules]
    groups = MOUNT_GROUPS.get(unit, {})
    selected = {groups[name]: name for name in names if name in groups}
    equipment['enabled'] = [name for name in dict.fromkeys(names)
                            if name not in groups or selected[groups[name]] == name]

def state(profile,unit):
    if unit not in profile['ownedUnits'] or unit not in DATA:raise ValueError('Modification vehicle is not owned')
    result=profile.setdefault('modifications',{}).setdefault(unit,{'owned':[],'enabled':[],'research':{},'target':'','excess':0})
    result.setdefault('ammunition',{})
    return result

def available(s,unit,module):
    d=DATA[unit]['modules'][module]
    if not performance(module,d) or any(req not in s['owned'] for req in requirements(d)):return False
    tier=d.get('tier',1)
    for previous in range(1,tier):
        needed=DATA[unit]['tierRequiredPurchases'].get(str(previous),0)
        bought=sum(1 for name in s['owned'] if DATA[unit]['modules'].get(name,{}).get('tier')==previous
                   and not DATA[unit]['modules'][name].get('isHidden',False))
        if bought<needed:return False
    return True

def choose(s,unit):
    if s['target'] or s.get('needsResearchSelection',False):return
    s['target']=next((name for name,d in DATA[unit]['modules'].items()
                      if name not in s['owned'] and s['research'].get(name,0)<d.get('reqExp',0)
                      and available(s,unit,name)), '')

def research_choices(s,unit):
    return [name for name,d in DATA[unit]['modules'].items()
            if name not in s['owned'] and s['research'].get(name,0)<d.get('reqExp',0)
            and available(s,unit,name)]

def _gold_price(d,remaining):
    required=max(1,d.get('reqExp',0))
    return (d.get('openCostGold',0)*remaining+required-1)//required

def _supply_limit(name,definition):
    if definition.get('tier',0)!=0 or definition.get('isHidden',False) or definition.get('costGold',0):
        return 0
    if not definition.get('ammoCount') and not (
            name=='tank_medical_kit_expendable' and definition.get('modClass')=='expendable'):
        return 0
    return definition.get('maxCount',0)


def _supply_quote(equipment,defs,purchased,spaded):
    owned=set(equipment['owned'])
    enabled=set(equipment['enabled']) | purchased
    inventory=equipment.get('ammunition',{})
    supplies={}
    silver=0
    for name,d in defs.items():
        maximum=_supply_limit(name,d)
        if maximum<=0:continue
        if name=='tank_medical_kit_expendable' and 'tank_medical_kit' not in enabled:continue
        required=requirements(d)
        if any(req not in owned for req in required):continue
        if not spaded and not purchased.intersection(required):continue
        price=d.get('value',0)
        missing=maximum-inventory.get(name,0)
        if price<=0 or missing<=0:continue
        supplies[name]=missing
        silver+=missing*price
    return supplies,silver


def _add_stock(equipment,supplies):
    inventory=equipment.setdefault('ammunition',{})
    for name,count in supplies.items():
        inventory[name]=inventory.get(name,0)+count


def initialize_vehicle_stock(profile,units):
    """Include native initial stock once with explicitly newly acquired vehicles."""
    owned=set(profile.get('ownedUnits',[]))
    for unit in dict.fromkeys(units):
        if unit not in owned or unit not in DATA:
            continue
        equipment=state(profile,unit)
        if equipment.get('initialStockGranted') is True:
            continue
        inventory=equipment['ammunition']
        for name,definition in DATA[unit]['modules'].items():
            maximum=_supply_limit(name,definition)
            if maximum>inventory.get(name,0):
                inventory[name]=maximum
        equipment['initialStockGranted']=True


def refill_unlocked_stock(profile,units):
    """Top up eligible supplies on explicitly targeted, fully modified owned vehicles.

    The account's existing automatic supply option authorizes spending. Each
    vehicle is funded in full or skipped, preserving caller order and crew slots.
    """
    if profile.get('options',{}).get('autoRefillSupplies') is not True:
        return []
    owned=set(profile.get('ownedUnits',[]))
    stock=[]
    for unit in dict.fromkeys(units):
        equipment=profile.get('modifications',{}).get(unit,{})
        if unit not in owned or unit not in DATA or equipment.get('spaded') is not True:
            continue
        supplies,silver=_supply_quote(equipment,DATA[unit]['modules'],set(),True)
        if not supplies or profile['silver']<silver:
            continue
        profile['silver']-=silver
        _add_stock(equipment,supplies)
        stock.append({'unit':unit,'supplies':supplies,'silver':silver})
    return stock


def bulk_quote(profile,unit,use_gold=False,refill_supplies=False):
    """Plan original performance rights without changing the profile.

    GE uses the same remaining-RP policy as an individual accelerated purchase.
    Already researched, unpaid modules stay in the separate SL purchase flow.
    Simulated ownership opens tiers and dependency chains in their normal order.
    """
    if type(use_gold) is not bool:raise ValueError('Invalid modification purchase currency')
    if unit not in profile['ownedUnits'] or unit not in DATA:raise ValueError('Modification vehicle is not owned')
    s=copy.deepcopy(profile.get('modifications',{}).get(unit,
        {'owned':[],'enabled':[],'research':{},'target':'','excess':0}))
    defs=DATA[unit]['modules']
    quote={'unit':unit,'useGold':use_gold,'silver':0,'gold':0,'modules':[],
           'blocked':[],'requiresSilver':0,'supplies':{},'supplySilver':0}
    while True:
        added=False
        for name in sorted(defs):
            d=defs[name]
            if name in s['owned'] or not available(s,unit,name):continue
            remaining=max(0,d.get('reqExp',0)-s['research'].get(name,0))
            if use_gold:
                if not remaining:continue
                price=_gold_price(d,remaining)
                if price<=0:continue
                quote['gold']+=price
            else:
                if remaining:continue
                quote['silver']+=d.get('value',0)
            quote['modules'].append(name);s['owned'].append(name);added=True
        if not added:break
    for name,d in defs.items():
        if name in s['owned'] or not performance(name,d):continue
        if s['research'].get(name,0)>=d.get('reqExp',0):
            quote['requiresSilver']+=d.get('value',0)
        quote['blocked'].append(name)
    if refill_supplies is True and (quote['modules'] or not use_gold):
        spaded=not any(not defs[name].get('isHidden',False) for name in quote['blocked'])
        quote['supplies'],quote['supplySilver']=_supply_quote(s,defs,set(quote['modules']),spaded)
        quote['silver']+=quote['supplySilver']
    return quote

def _purchase_bulk(profile,payload):
    quote=bulk_quote(profile,payload.get('unit'),payload.get('useGold') is True,
                     payload.get('refillSupplies') is True)
    for key,field in (('quotedGold','gold'),('quotedSilver','silver'),('quotedSupplies','supplies')):
        if key in payload and payload[key]!=quote[field]:
            raise ValueError('Modification purchase quote changed; review the current price')
    if 'quotedModules' in payload:
        quoted = payload['quotedModules']
        if (not isinstance(quoted, list) or any(not isinstance(name, str) for name in quoted)
                or sorted(quoted) != sorted(quote['modules'])):
            raise ValueError('Modification purchase quote changed; review the current price')
    if profile['silver']<quote['silver'] or profile['gold']<quote['gold']:
        raise ValueError('Insufficient modification purchase balance')
    if not quote['modules'] and not quote['supplies']:return
    s=state(profile,quote['unit']);defs=DATA[quote['unit']]['modules']
    profile['silver']-=quote['silver'];profile['gold']-=quote['gold']
    for name in quote['modules']:
        s['research'][name]=defs[name].get('reqExp',0)
        s['owned'].append(name)
        if s['target']==name:s['target']=''
    _mount_modules(s, quote['unit'], quote['modules'])
    _add_stock(s,quote['supplies'])
    if not quote['modules']:return
    if not s['target'] and research_choices(s,quote['unit']):s['needsResearchSelection']=True
    choose(s,quote['unit'])

def _auto_purchase_researched(profile,unit):
    if profile.get('options',{}).get('autoBuyModifications') is not True:return []
    s=state(profile,unit);purchased=[]
    while True:
        added=False
        for name,d in DATA[unit]['modules'].items():
            if name in s['owned'] or not available(s,unit,name):continue
            if s['research'].get(name,0)<d.get('reqExp',0):continue
            price=d.get('value',0)
            if price>profile['silver']:continue
            profile['silver']-=price;s['owned'].append(name);_mount_modules(s, unit, [name])
            purchased.append(name);added=True
        if not added:return purchased

def update_distinction(profile,unit,s):
    definition=DATA[unit]
    if not definition['fullModsIncluded']:
        return None
    required=definition['modules'].get(DISTINCTION,{}).get('reqExp',0)
    if required<=0:
        return None
    before=s['research'].get(DISTINCTION,0)
    earned=profile.get('unitExperience',{}).get(unit,0)
    after=min(required,max(before,earned))
    if after>0:
        s['research'][DISTINCTION]=after
    if after==required:
        if DISTINCTION not in s['owned']:
            s['owned'].append(DISTINCTION)
        if DISTINCTION not in s['enabled']:
            s['enabled'].append(DISTINCTION)
    if after>before:
        return {'unit':unit,'module':DISTINCTION,'before':before,'after':after,
                'added':after-before,'required':required,'purchased':after==required}
    return None

def sync(profile):
    before=json.dumps(profile.get('modifications',{}),sort_keys=True)
    sync_units(profile,profile['ownedUnits'])
    return before!=json.dumps(profile.get('modifications',{}),sort_keys=True)


def _sync_economy_names(equipment, economy):
    """Carry saved rights and progress to replacements in the native catalog."""
    renamed = economy['renamedModules']
    for key in ('owned', 'enabled'):
        equipment[key] = list(dict.fromkeys(renamed.get(name, name) for name in equipment[key]))
    research = equipment['research']
    for previous, current in renamed.items():
        if previous in research:
            research[current] = max(research.get(current, 0), research.pop(previous))
    target = renamed.get(equipment['target'], equipment['target'])
    equipment['target'] = target if target in economy['modules'] else ''


def sync_units(profile, units):
    """Refresh module entitlements after a change affecting these vehicles."""
    owned = set(profile['ownedUnits'])
    for unit in dict.fromkeys(units):
        if unit not in DATA or unit not in owned:continue
        s=state(profile,unit);defs=DATA[unit]['modules']
        for name, required in DATA[unit].get('formerlyFreeResearchModules', {}).items():
            if name in s['owned'] and s['research'].get(name, 0) < required:
                s['owned'].remove(name)
                if name in s['enabled']:
                    s['enabled'].remove(name)
        economy = DYNAMIC_BR.get(unit, {}).get('purchaseEconomy')
        if economy is not None:
            _sync_economy_names(s, economy)
        included=DATA[unit]['fullModsIncluded'] and not s.get('fullGranted',False)
        prerequisite_modules = (DYNAMIC_BR.get(unit, {}).get('moduleDefinitions', {}).keys()
                                | WEAPON_ENTITLEMENTS.get(unit, {}).get('requiredModDefinitions', {}).keys())
        for name,d in defs.items():
            if name in prerequisite_modules:
                continue
            if performance(name,d) and (included or not d.get('reqExp',0) and not d.get('value',0)):
                if name not in s['owned']:s['owned'].append(name);s['enabled'].append(name)
        # Free follow-up weapons unlock with their prerequisite. Existing
        # premium aircraft receive the new included modules on the same terms.
        pending = {name for name in prerequisite_modules if name in defs and name not in s['owned']
                   and performance(name, defs[name])
                   and (DATA[unit]['fullModsIncluded'] or not (defs[name].get('reqExp') or defs[name].get('value')))}
        while pending:
            unlocked = {name for name in pending if all(req in s['owned'] for req in requirements(defs[name]))}
            if not unlocked:
                break
            for name in sorted(unlocked):
                s['owned'].append(name)
                s['enabled'].append(name)
            pending -= unlocked
        grant_hidden_weapon_modules(s, unit, defs)
        # The original talisman cannot be deactivated. Restore its equipment
        # flag only when its permanent ownership is already saved.
        if TALISMAN in s['owned'] and TALISMAN not in s['enabled']:
            s['enabled'].append(TALISMAN)
        if unit in MOUNT_GROUPS:
            _mount_modules(s, unit)
        if included:s['fullGranted']=True;s['target']=''
        update_distinction(profile,unit,s)
        target=defs.get(s['target'],{})
        if target.get('reqExp',0)>0 and s['research'].get(s['target'],0)>=target['reqExp']:
            s['needsResearchSelection']=True
        choose(s,unit)
        relevant=[name for name,d in defs.items() if performance(name,d) and not d.get('isHidden',False)]
        s['spaded']=bool(relevant) and all(name in s['owned'] for name in relevant)

def award(profile,unit,amount):
    if unit not in DATA:return []
    if type(amount) is not int or amount<0:raise ValueError('Invalid modification research award')
    s=state(profile,unit);choose(s,unit);target=s['target']
    distinction=update_distinction(profile,unit,s)
    progress=[distinction] if distinction is not None else []
    if not target or s.get('needsResearchSelection',False):
        s['excess']+=amount
        return progress
    required=DATA[unit]['modules'][target].get('reqExp',0)
    before=s['research'].get(target,0);added=min(amount,max(0,required-before))
    s['research'][target]=before+added;s['excess']+=amount-added
    purchased=[]
    tier_bonus=0
    if before+added>=required:
        s['needsResearchSelection']=True
        purchased=_auto_purchase_researched(profile,unit)
        if added:
            tier=DATA[unit]['modules'][target]['tier']
            tier_modules={name:d['reqExp'] for name,d in DATA[unit]['modules'].items()
                          if d.get('tier')==tier and performance(name,d)
                          and not d.get('isHidden') and d.get('reqExp',0)>0}
            awarded=s.get('awardedTiers',[])
            if str(tier) not in awarded and tier_modules and all(
                    name in s['owned'] or s['research'].get(name,0)>=exp
                    for name,exp in tier_modules.items()):
                # modsTierExpToAircraftCoef in the original config/rank.blk.
                tier_bonus=(sum(tier_modules.values())+2)//5
                s.setdefault('awardedTiers',[]).append(str(tier))
    if added:
        progress.append({'unit':unit,'module':target,'before':before,'after':before+added,'added':added,
                         'required':required,'purchased':target in purchased,
                         **({'tierBonus':tier_bonus} if tier_bonus else {})})
    return progress

def validate_ammunition_selection(profile, unit, names):
    """Check the named spawn loadout as well as the separate resupply request."""
    if not isinstance(names, list) or len(names) > 64 or any(not isinstance(name, str) for name in names):
        raise ValueError('Invalid ammunition selection')
    definitions = DATA.get(unit, {}).get('modules', {})
    owned = profile.get('modifications', {}).get(unit, {}).get('owned', ())
    for name in names:
        definition = definitions.get(name)
        # Stock belts and built-in gun IDs can be sent without an economy row.
        if definition and definition.get('ammoCount') and any(req not in owned for req in requirements(definition)):
            raise ValueError('Ammunition modification is locked')


def prepare_ammunition(profile,unit,entries):
    # Mixed weapons and modern countermeasure systems have more than four
    # native slots. Validate each entry instead of truncating that loadout.
    if not isinstance(entries,list) or len(entries)>64:raise ValueError('Invalid ammunition load')
    s=state(profile,unit);defs=DATA[unit]['modules'];needed={}
    for entry in entries:
        if not isinstance(entry,dict):raise ValueError('Invalid ammunition load entry')
        name=entry.get('module');count=entry.get('count')
        if type(count) is not int or not 0<=count<=10000:raise ValueError('Invalid ammunition load quantity')
        d=defs.get(name)
        if not d or not d.get('ammoCount'):continue
        if any(req not in s['owned'] for req in requirements(d)):raise ValueError('Ammunition modification is locked')
        needed[name]=needed.get(name,0)+math.ceil(count/d['ammoCount'])
    for name,count in needed.items():
        d=defs[name]
        missing=max(0,count-s['ammunition'].get(name,0))
        if missing:apply(profile,'purchase_modification',{'unit':unit,'module':name,'count':missing})

def refill_ammunition_stock(profile,payload):
    """Fill selected unlocked ammunition to each original storage limit."""
    enabled=profile.get('options',{}).get('autoRefillSupplies',payload.get('enabled'))
    if enabled is not True:
        raise ValueError('Automatic ammunition replenishment is disabled')
    unit=payload.get('unit')
    names=payload.get('modules')
    if not isinstance(names,list) or not 1<=len(names)<=64 or any(not isinstance(n,str) for n in names):
        raise ValueError('Invalid ammunition refill selection')
    if unit not in profile.get('ownedUnits',[]) or unit not in DATA:
        raise ValueError('Ammunition vehicle is not owned')
    equipment=profile.get('modifications',{}).get(unit,{})
    inventory=equipment.get('ammunition',{})
    owned=equipment.get('owned',[])
    purchases=[]
    silver=0
    for name in dict.fromkeys(names):
        definition=DATA[unit]['modules'].get(name,{})
        maximum=definition.get('maxCount',0)
        if not definition.get('ammoCount') or definition.get('tier',0)!=0 or maximum<1 \
                or definition.get('costGold',0) or any(n not in owned for n in requirements(definition)):
            raise ValueError('Ammunition cannot be automatically replenished')
        missing=max(0,maximum-inventory.get(name,0))
        if missing:
            purchases.append((name,missing))
            silver+=missing*definition.get('value',0)
    if profile['silver']<silver:
        raise ValueError('Insufficient Silver Lions for full ammunition stock')
    for name,missing in purchases:
        # Native inventories may exceed the ordinary single-purchase limit.
        while missing:
            count=min(missing,10000)
            apply(profile,'purchase_modification',{'unit':unit,'module':name,'count':count})
            missing-=count

def apply(profile,action,payload):
    if action=='set_auto_buy_modifications':
        value=payload.get('enabled')
        if type(value) is not bool:raise ValueError('Automatic modification purchase must be boolean')
        profile.setdefault('options',{})['autoBuyModifications']=value
        return
    if action=='purchase_all_modifications':
        return _purchase_bulk(profile,payload)
    unit=payload.get('unit');s=state(profile,unit);defs=DATA[unit]['modules']
    if action=='equip_modifications':
        names=payload.get('modules');enable=payload.get('enabled')
        if not isinstance(names,list) or len(names)>128 or type(enable) is not bool:raise ValueError('Invalid modification equipment')
        for name in names:
            if name not in defs or name not in s['owned']:raise ValueError('Modification is not purchased')
            if name==TALISMAN and not enable:raise ValueError('The original talisman cannot be deactivated')
            if enable and any(req not in s['owned'] for req in requirements(defs[name])):raise ValueError('Missing required modification')
        if enable:
            _mount_modules(s, unit, names)
            enabled=set(s['enabled'])
        else:
            enabled=set(s['enabled'])
            enabled.difference_update(names)
            groups = MOUNT_GROUPS.get(unit, {})
            while True:
                remove = {name for name in enabled if name in defs and any(
                    req not in enabled and (req not in groups or groups[req] != groups.get(name))
                    for req in requirements(defs[name]))}
                if not remove:break
                enabled.difference_update(remove)
        s['enabled']=[name for name in s['owned'] if name in enabled]
        return
    name=payload.get('module')
    if action=='purchase_modification' and name==TALISMAN:
        definition=defs.get(name)
        count=payload.get('count',1)
        if type(count) is not int or count!=1:
            raise ValueError('A talisman is a permanent single purchase')
        price=definition.get('costGold') if definition else None
        if not definition or type(price) is not int or price<=0 or definition.get('value',0)!=0:
            raise ValueError('This vehicle has no separately priced talisman')
        if any(req not in s['owned'] for req in requirements(definition)):
            raise ValueError('Talisman modification is locked')
        if name in s['owned']:
            if name not in s['enabled']:s['enabled'].append(name)
            return
        if profile['gold']<price:raise ValueError('Insufficient Golden Eagles for talisman')
        profile['gold']-=price
        s['owned'].append(name)
        s['enabled'].append(name)
        return
    if action=='purchase_modification' and name in defs and defs[name].get('tier',0)==0 and (defs[name].get('ammoCount') or defs[name].get('modClass')=='expendable'):
        d=defs[name];count=payload.get('count',1)
        if type(count) is not int or count<1 or count>10000:raise ValueError('Invalid ammunition purchase quantity')
        if any(req not in s['owned'] for req in requirements(d)):raise ValueError('Ammunition modification is locked')
        held=s['ammunition'].get(name,0);maximum=d.get('maxCount',10000)
        if held+count>maximum:raise ValueError('Ammunition storage limit exceeded')
        cost=d.get('value',0)*count;gold=d.get('costGold',0)*count
        if profile['silver']<cost or profile['gold']<gold:raise ValueError('Insufficient ammunition purchase balance')
        profile['silver']-=cost;profile['gold']-=gold;s['ammunition'][name]=held+count
        return
    if name not in defs or not performance(name,defs[name]):raise ValueError('Unsupported research modification')
    d=defs[name]
    if action=='set_mod_research':
        if name not in research_choices(s,unit):raise ValueError('Modification research is locked or already complete')
        s['target']=name;s['needsResearchSelection']=False
        if s['excess']:
            spare=s['excess'];s['excess']=0
            return award(profile,unit,spare)
        return
    if name in s['owned']:return
    if not available(s,unit,name):raise ValueError('Modification prerequisites are locked')
    remaining=max(0,d.get('reqExp',0)-s['research'].get(name,0));gold=0
    if remaining:
        if payload.get('useGold') is not True:raise ValueError('Modification research is incomplete')
        gold=_gold_price(d,remaining)
        if gold<=0:raise ValueError('Modification cannot be accelerated for gold')
    silver=0 if remaining else d.get('value',0)
    if profile['silver']<silver or profile['gold']<gold:raise ValueError('Insufficient modification purchase balance')
    profile['silver']-=silver;profile['gold']-=gold
    s['research'][name]=d.get('reqExp',0);s['owned'].append(name);_mount_modules(s, unit, [name])
    if s['target']==name:s['target']=''
    choose(s,unit)
