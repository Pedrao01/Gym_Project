class PaymentAlreadyUsed(Exception):
    pass


class IdDoesNotExists(Exception):
    pass


class MercadoPagoError(Exception):
    pass


class IncorrectToken(MercadoPagoError):
    pass


class MPUnavailable(MercadoPagoError):
    pass
