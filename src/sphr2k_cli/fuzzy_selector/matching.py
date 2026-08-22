def fuzzy_match(target: str, query: str) -> bool:
    if not query:
        return True
    characters = iter(target.casefold())
    return all(character in characters for character in query.casefold())
