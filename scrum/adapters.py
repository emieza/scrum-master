from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter


class AccountAdapter(DefaultAccountAdapter):
    """Els superusuaris no han de confirmar el correu per poder entrar."""

    def pre_login(self, request, user, **kwargs):
        response = super().pre_login(request, user, **kwargs)
        if response:
            return response
        if user.is_superuser:
            email = (kwargs.get("email") or user.email or "").strip().lower()
            if email:
                address, _ = EmailAddress.objects.get_or_create(
                    user=user,
                    email=email,
                    defaults={"verified": True},
                )
                address.set_verified()
                address.set_as_primary(conditional=True)
        return None


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    """Els comptes socials no s'enllacen automàticament per correu.

    L'usuari ha d'entrar amb el mètode original o confirmar el correu abans
    de vincular un proveïdor extern.
    """
