class DependencyLayout:
    """The logical paths nsdeploy expects a dependency source to publish.

    This is the naming contract between nsdeploy and a dependency source. Keeping it in one
    place makes the contract visible and lets a source that organizes its files differently
    see what it has to provide.

    A logical path is what an agent network asks for, such as
    `registries/aaosa.hocon`. It is not necessarily where the source keeps the file —
    resolving one to the other is `DependencyWorkspace`'s business, not this class's.
    """

    # Where shared agent-network definitions live, which a network includes by path.
    REGISTRIES: str = "registries"
