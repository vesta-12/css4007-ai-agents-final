"""Extract complete key and column references without treating file text as permission."""
import re


def veto(passages):
    """Negation or conflicting directives require a manual decision, never an auto-fill."""
    for ref in passages:
        for sentence in re.split(r'(?<=[.!?;])\s+', ref['quote'].casefold()):
            # Only negations about source choice, fill, and normalization are relevant.
            # "Do not overwrite populated cells" is consistent with a fill-only rule.
            if re.fullmatch(r'(?:поля |ключи )?(?:исходного реестра|источника) (?:автоматически )?не нормализуются[.]?', sentence):
                continue  # Our trim operation is target-only.
            operation = (r'пробел|нормализ|(?:подтверждающ\w*|первичн\w*) источник|заполн|перенос|перенес|'
                         r'изменять|исправлять|менять|автоматическ\w* правк|'
                         r'auto.?fix|trim|fill|source|change|modify')
            negation = (r'\b(?:не\s+(?:разреш|допуска|следует|заполня|является|счита|можно|'
                        r'удал|убирать|менять|исправлять|использ|перенос|нормализ)|'
                        r'нельзя|запрещ|не\s+первичн|not\s+(?:allowed|permitted|an?\s+authoritative|'
                        r'authoritative|fill|trim)|forbidden|never\s+(?:fill|trim)|do\s+not)')
            if re.search(negation,sentence) and re.search(operation,sentence):
                return True
    return False


def named_sources(passages, schemas):
    context = {}
    for ref in passages:
        text = ref['quote']
        names = [n for n in schemas if n in text]
        if text.startswith('#'):
            context[ref['file']] = names[0] if len(names) == 1 else None
        if re.search(r'(?:подтверждающ\w*|первичн\w*) источник|authoritative source',text,re.I):
            for name in names or [context.get(ref['file'])]:
                if name:
                    yield ref, name


def shared_rule(passages, schemas, single):
    """Resolve a source and composite key from the dictionary, even in larger archives."""
    refs = []
    sources = list(named_sources(passages, schemas))
    # If the brief explicitly requests a comparison and the dictionary identifies
    # the full key and confirmed value, ask the organizer to designate the source.
    hypothesis = not sources
    if hypothesis:
        for ref in passages:
            text = ref['quote']
            if not re.search(r'полный ключ|full key',text,re.I) or not re.search(r'подтвержд|confirm',text,re.I):
                continue
            for n in schemas:
                if n in text and any(n in p['quote'] and re.search(r'сопостав|match|join',p['quote'],re.I)
                                     for p in passages):
                    sources.append((ref,n))
    source = single([n for _, n in sources])
    refs.append(sources[0][0])

    def columns(text, name):
        return list(dict.fromkeys(c for c in re.findall(r'\w+',text) if c in schemas[name]))

    keys = []
    for ref in passages:
        for phrase in re.split(r'[;]|\.\s+',ref['quote']):
            if not re.search(r'полный ключ|full key',phrase,re.I):
                continue
            parts = phrase.split(',')
            clause = next(s for s in parts if re.search(r'полный ключ|full key',s,re.I))
            if re.search(r'(?:—|-)\s*(?:полный ключ|full key)',clause,re.I):
                phrase = clause
            found = columns(phrase,source)
            if found:
                keys.append(found)
                refs.append(ref)
    key = single(keys)
    candidates = [n for n in schemas if n != source and set(key) <= set(schemas[n])]
    if len(candidates) > 1:
        declared = {c for ref, _ in sources for c in columns(ref['quote'],source) if c not in key}
        candidates = [n for n in candidates if declared.intersection(schemas[n])]
    target = single(candidates)
    common = (set(schemas[target]) & set(schemas[source])) - set(key)
    if len(common)==1:
        tv = sv = next(iter(common))
    else:
        tv = single([c for ref,_ in sources for c in columns(ref['quote'],target) if c not in key])
        sv = single([c for c in schemas[source] if c not in key and
                     (tv.endswith('_'+c) or c.endswith('_'+tv))])
    return source,target,key,tv,sv,refs,hypothesis
