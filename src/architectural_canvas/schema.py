# SPDX-License-Identifier: Apache-2.0
# Adapted from ArchJIA 0.8.0 strict schema validator.
"""Small strict validator for the published canvas JSON contracts."""
import math
import re


def _equal(left, right):
    """JSON equality: mathematical numbers compare equally, booleans stay distinct."""
    if type(left) in (int, float) and type(right) in (int, float):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_equal(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_equal(a, b) for a, b in zip(left, right))
    return left == right


def validate_arguments(value, schema, path='arguments'):
    if not isinstance(schema, dict):
        raise ValueError(path + ': invalid schema')
    if 'const' in schema and not _equal(value, schema['const']):
        raise ValueError(path + ': value does not match const')
    if 'enum' in schema and not any(_equal(value, x) for x in schema['enum']):
        raise ValueError(path + ': value is outside enum')
    kinds = {'object': lambda x: isinstance(x, dict), 'array': lambda x: isinstance(x, list),
             'string': lambda x: isinstance(x, str), 'boolean': lambda x: type(x) is bool,
             'integer': lambda x: type(x) is int, 'number': lambda x: type(x) in (int, float),
             'null': lambda x: x is None}
    types = schema.get('type')
    if isinstance(types, str): types = [types]
    if types and not any(kinds[t](value) for t in types):
        raise ValueError(path + ': wrong JSON type')
    for keyword in ('allOf', 'anyOf', 'oneOf'):
        if keyword not in schema: continue
        passed = 0
        for branch in schema[keyword]:
            try: validate_arguments(value, branch, path); passed += 1
            except ValueError: pass
        if (keyword == 'allOf' and passed != len(schema[keyword])) or (keyword == 'anyOf' and not passed) or (keyword == 'oneOf' and passed != 1):
            raise ValueError(path + ': ' + keyword + ' constraint failed')
    if isinstance(value, dict):
        if any(not isinstance(k, str) for k in value): raise ValueError(path + ': keys must be strings')
        missing = set(schema.get('required', [])) - set(value)
        if missing: raise ValueError(path + ': missing ' + ', '.join(sorted(missing)))
        for bound, op in [('minProperties', lambda a,b:a<b), ('maxProperties', lambda a,b:a>b)]:
            if bound in schema and op(len(value),schema[bound]): raise ValueError(path + ': ' + bound)
        props = schema.get('properties', {})
        for key, item in value.items():
            child = props.get(key, schema.get('additionalProperties', {}))
            if child is False: raise ValueError(path + ': unknown property ' + key)
            if isinstance(child,dict): validate_arguments(item,child,path+'.'+key)
    if isinstance(value, list):
        for bound, op in [('minItems',lambda a,b:a<b),('maxItems',lambda a,b:a>b)]:
            if bound in schema and op(len(value),schema[bound]): raise ValueError(path + ': ' + bound)
        if schema.get('uniqueItems') and any(_equal(item, earlier) for i,item in enumerate(value) for earlier in value[:i]):
            raise ValueError(path + ': duplicate items')
        if isinstance(schema.get('items'),dict):
            for i,item in enumerate(value): validate_arguments(item,schema['items'],path+'['+str(i)+']')
    if isinstance(value,str):
        if len(value)<schema.get('minLength',0) or len(value)>schema.get('maxLength',2**31): raise ValueError(path + ': invalid string length')
        if 'pattern' in schema and re.search(schema['pattern'],value) is None: raise ValueError(path + ': pattern mismatch')
    if type(value) in (int,float):
        try: finite = math.isfinite(value)
        except OverflowError: finite = False
        if not finite: raise ValueError(path + ': number must be finite and representable')
        for key,op in [('minimum',lambda a,b:a<b),('maximum',lambda a,b:a>b),('exclusiveMinimum',lambda a,b:a<=b),('exclusiveMaximum',lambda a,b:a>=b)]:
            if key in schema and op(value,schema[key]): raise ValueError(path + ': ' + key)
