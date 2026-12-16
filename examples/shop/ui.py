import service


def render(view, n):
    view.total = service.total(n)


def click(view):
    render(view, 0)
