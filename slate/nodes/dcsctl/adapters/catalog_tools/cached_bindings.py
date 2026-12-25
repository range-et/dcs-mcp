def cached_bindings(profile: Path, aircraft: str) -> list[native_commands.Binding]:
    path = profile / 'dcsctl' / f'catalog-{aircraft}.tsv'
    if not path.is_file():
        return []

    content = path.read_text()
    if len(content) > 2_000_000:
        raise InvalidInputError('Invalid cached aircraft catalogue')

    lines = content.splitlines()
    if not lines:
        raise InvalidInputError('Invalid cached aircraft catalogue')

    header = lines[0].split('\t')
    if len(header) != 3 or header[0] != '1' or header[2] != aircraft:
        raise InvalidInputError('Invalid cached aircraft catalogue')

    bindings = []
    for line in lines[1:]:
        fields = line.split('\t')
        if len(fields) not in (4, 5):
            raise InvalidInputError('Invalid cached control')
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}', fields[0]):
            raise InvalidInputError('Invalid cached control')
        bindings.append(native_commands.Binding(*fields))

    return bindings
