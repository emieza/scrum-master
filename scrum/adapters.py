from allauth.socialaccount.adapter import DefaultSocialAccountAdapter


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    """Els comptes socials no s'enllacen automàticament per correu.

    L'usuari ha d'entrar amb el mètode original o confirmar el correu abans
    de vincular un proveïdor extern.
    """
