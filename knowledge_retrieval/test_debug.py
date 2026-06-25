line = '"魚油,Contraindication_Drug,抗凝血劑,可能影響凝血效果,",'
print('Original:', repr(line))
print('endswith("，"):', line.endswith(',"'))
line_stripped = line.rstrip(',')
print('After rstrip comma:', repr(line_stripped))
print('startswith quote:', line_stripped.startswith('"'))
print('endswith quote:', line_stripped.endswith('"'))
if line_stripped.startswith('"') and line_stripped.endswith('"'):
    line_clean = line_stripped[1:-1]
    print('After removing outer quotes:', repr(line_clean))


