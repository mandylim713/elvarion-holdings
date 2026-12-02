from decimal import Decimal
from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.urls import reverse
from .models import (
    UserProfile, InvestmentArea, InvestmentPlan,
    LoanTierCriteria, LoanTermConfig, LoanApplication,
    DepositRequest, KYCSubmission, CompanySetting
)


class BaseTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.settings = CompanySetting.get_settings()
        
        # Configure Loan Tiers
        self.tier1 = LoanTierCriteria.objects.create(
            tier_name='Bronze Executive Line',
            min_deposit_required=Decimal('25000.00'),
            min_loan_amount=Decimal('300000.00'),
            max_loan_amount=Decimal('799000.00'),
            badge='BRONZE',
            order=1
        )
        self.tier2 = LoanTierCriteria.objects.create(
            tier_name='Gold Sovereign Syndicate',
            min_deposit_required=Decimal('50000.00'),
            min_loan_amount=Decimal('800000.00'),
            max_loan_amount=Decimal('1000000.00'),
            badge='GOLD',
            order=2
        )

        # Admin user
        self.admin_user = User.objects.create_superuser(
            username='admin_test',
            email='admin@elvarion.test',
            password='AdminPassword123!'
        )
        UserProfile.objects.create(user=self.admin_user, kyc_status='verified')


class TestAuthenticationAndRegistration(BaseTestCase):
    def test_successful_registration(self):
        """Test institutional registration with classification and profile setup"""
        data = {
            'full_name': 'Lord Alexander Sterling',
            'account_type': 'corporate',
            'username': 'sterling_test',
            'email': 'alexander@sterling-holdings.test',
            'country': 'United Kingdom',
            'phone_code': '+44',
            'phone': '7911 123456',
            'password': 'VaultSecurePassword123!',
            'password_confirm': 'VaultSecurePassword123!',
        }
        response = self.client.post(reverse('register'), data, follow=True)
        self.assertEqual(response.status_code, 200)

        user = User.objects.get(username='sterling_test')
        self.assertEqual(user.first_name, 'Lord')
        self.assertEqual(user.last_name, 'Alexander Sterling')
        self.assertTrue(hasattr(user, 'profile'))
        self.assertEqual(user.profile.account_type, 'corporate')
        self.assertEqual(user.profile.country, 'United Kingdom')
        self.assertEqual(user.profile.kyc_status, 'unverified')

    def test_registration_password_mismatch(self):
        """Test registration rejection when passwords do not match"""
        data = {
            'full_name': 'Test Investor',
            'username': 'mismatch_user',
            'email': 'mismatch@test.com',
            'password': 'Password123!',
            'password_confirm': 'DifferentPassword123!',
        }
        response = self.client.post(reverse('register'), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='mismatch_user').exists())

    def test_login_with_username_and_email(self):
        """Test client authentication using username as well as email"""
        user = User.objects.create_user(
            username='client_alpha',
            email='alpha@privatevault.test',
            password='ClientPassword123!'
        )
        UserProfile.objects.create(user=user)

        # Test login with username
        resp1 = self.client.post(reverse('login'), {
            'identifier': 'client_alpha',
            'password': 'ClientPassword123!'
        }, follow=True)
        self.assertTrue(resp1.context['user'].is_authenticated)
        self.client.logout()

        # Test login with email
        resp2 = self.client.post(reverse('login'), {
            'identifier': 'alpha@privatevault.test',
            'password': 'ClientPassword123!'
        }, follow=True)
        self.assertTrue(resp2.context['user'].is_authenticated)


class TestKYCComplianceWorkflow(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            username='investor_kyc_test',
            email='investor@kyc.test',
            password='TestPassword123!'
        )
        self.profile = UserProfile.objects.create(
            user=self.user,
            kyc_status='unverified',
            country='Switzerland',
            email_verified=True
        )

    def test_submit_kyc_dossier(self):
        """Test investor submitting full KYC compliance credentials"""
        self.client.login(username='investor_kyc_test', password='TestPassword123!')
        
        data = {
            'full_legal_name': 'Alexander von Sterling',
            'date_of_birth': '1982-04-12',
            'residential_address': 'Bahnhofstrasse 45',
            'city': 'Zurich',
            'postal_code': '8001',
            'country': 'Switzerland',
            'id_type': 'passport',
            'id_number': 'CH98402819',
            'source_of_wealth': 'investments',
            'estimated_net_worth': '$5,000,000 - $20,000,000',
            'pep_status': '0',
        }
        response = self.client.post(reverse('submit_kyc'), data, follow=True)
        self.assertEqual(response.status_code, 200)

        # Verify submission created
        kyc = KYCSubmission.objects.get(user=self.user)
        self.assertEqual(kyc.full_legal_name, 'Alexander von Sterling')
        self.assertEqual(kyc.id_number, 'CH98402819')
        self.assertEqual(kyc.status, 'pending')

        # Verify user profile status set to pending
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.kyc_status, 'pending')

    def test_admin_approve_and_reject_kyc(self):
        """Test compliance director approving KYC submission and upgrading profile"""
        kyc = KYCSubmission.objects.create(
            user=self.user,
            full_legal_name='Alexander von Sterling',
            residential_address='Bahnhofstrasse 45',
            city='Zurich',
            postal_code='8001',
            country='Switzerland',
            id_type='passport',
            id_number='CH98402819',
            status='pending'
        )
        self.profile.kyc_status = 'pending'
        self.profile.save()

        # Admin logs in and approves KYC
        self.client.login(username='admin_test', password='AdminPassword123!')
        url = reverse('admin_kyc_action', kwargs={'submission_id': kyc.id, 'action': 'approve'})
        resp = self.client.post(url, {'admin_notes': 'Verified against passport registry.'}, follow=True)
        self.assertEqual(resp.status_code, 200)

        kyc.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(kyc.status, 'approved')
        self.assertEqual(self.profile.kyc_status, 'verified')

        # Test reject action
        url_reject = reverse('admin_kyc_action', kwargs={'submission_id': kyc.id, 'action': 'reject'})
        resp_reject = self.client.post(url_reject, {'admin_notes': 'Document blurry.'}, follow=True)
        self.assertEqual(resp_reject.status_code, 200)

        kyc.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(kyc.status, 'rejected')
        self.assertEqual(self.profile.kyc_status, 'unverified')


class TestTreasuryDepositWorkflow(BaseTestCase):
    def setUp(self):
        super().setUp()
        cs = CompanySetting.get_settings(); cs.disabled_deposit_methods = ''; cs.save()   # enable all for this test
        self.user = User.objects.create_user(
            username='investor_deposit_test',
            email='deposit@investor.test',
            password='TestPassword123!'
        )
        self.profile = UserProfile.objects.create(
            user=self.user,
            wallet_balance=Decimal('0.00'),
            total_deposited=Decimal('0.00'),
            email_verified=True
        )

    def test_no_free_credit_shortcut(self):
        """A deposit can never credit itself, whatever the form says"""
        self.client.login(username='investor_deposit_test', password='TestPassword123!')
        self.client.post(reverse('submit_deposit'), {
            'amount': '25000.00', 'method': 'USDT_TRC20', 'proof_hash': 'TRX89410294829104', 'is_demo_instant': '1'}, follow=True)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.wallet_balance, Decimal('0.00'))
        self.assertEqual(DepositRequest.objects.get(user=self.user).status, 'pending')

    def test_pending_deposit_approved_by_admin(self):
        """Test standard deposit pending audit, approved by director desk"""
        self.client.login(username='investor_deposit_test', password='TestPassword123!')

        data = {
            'amount': '50000.00',
            'method': 'BANK_WIRE',
            'proof_hash': 'JPMC-WIRE-9820491', 'bank_name': 'JPM', 'account_name': 'Test', 'account_number': '123456',
        }
        self.client.post(reverse('submit_deposit'), data, follow=True)

        dep = DepositRequest.objects.get(user=self.user)
        self.assertEqual(dep.status, 'pending')
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.wallet_balance, Decimal('0.00'))

        # Admin logs in to approve deposit
        self.client.login(username='admin_test', password='AdminPassword123!')
        url = reverse('admin_deposit_action', kwargs={'deposit_id': dep.id, 'action': 'approve'})
        resp = self.client.post(url, follow=True)
        self.assertEqual(resp.status_code, 200)

        dep.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(dep.status, 'approved')
        self.assertEqual(self.profile.wallet_balance, Decimal('50000.00'))
        self.assertEqual(self.profile.total_deposited, Decimal('50000.00'))

        # Check tier 2 unlocked
        tier = self.profile.get_eligible_loan_tier()
        self.assertEqual(tier.tier_name, 'Gold Sovereign Syndicate')


# ---------------------------------------------------------------- new features
from datetime import timedelta
from unittest import mock
from django.core import mail
from django.test import override_settings
from django.utils import timezone
from . import accrual, otp
from .models import UserInvestment, Transaction, TradingAsset, OptionTrade, EmailOTP


class TestRoiAccrual(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('roi_user', 'roi@example.com', 'Passw0rd!x')
        self.profile = UserProfile.objects.create(user=self.user, wallet_balance=Decimal('0.00'))
        area = InvestmentArea.objects.create(name='A', slug='a')
        self.plan = InvestmentPlan.objects.create(area=area, title='Daily 2%', roi_percentage=Decimal('2.00'),
                                                  duration_unit='daily', duration_count=10, capital_returned=True)

    def _inv(self, days_ago):
        start = timezone.now() - timedelta(days=days_ago)
        return UserInvestment.objects.create(user=self.user, plan=self.plan, amount=Decimal('1000.00'), start_date=start,
                                             end_date=start + timedelta(days=10), status='active')

    def test_roi_is_paid_into_wallet_and_not_twice(self):
        inv = self._inv(5)                      # half way: 10 days x 2% x 1000 = 200 total, 100 earned
        accrual.accrue_investment(inv.id)
        self.profile.refresh_from_db()
        self.assertAlmostEqual(float(self.profile.wallet_balance), 100.0, delta=0.5)
        first = self.profile.wallet_balance
        accrual.accrue_investment(inv.id)       # immediately again: nothing new beyond a few cents
        self.profile.refresh_from_db()
        self.assertAlmostEqual(float(self.profile.wallet_balance), float(first), delta=0.05)
        self.assertEqual(Transaction.objects.filter(user=self.user, txn_type='roi_payout').count(), 1)  # one row per day

    def test_maturity_pays_rest_and_returns_capital(self):
        inv = self._inv(11)
        accrual.accrue_investment(inv.id)
        inv.refresh_from_db(); self.profile.refresh_from_db()
        self.assertEqual(inv.status, 'completed')
        self.assertEqual(self.profile.wallet_balance, Decimal('1200.00'))   # 200 ROI + 1000 capital
        accrual.accrue_investment(inv.id)                                    # no double payout
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.wallet_balance, Decimal('1200.00'))


class TestQuickTrade(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('qt_user', 'qt@example.com', 'Passw0rd!x')
        self.profile = UserProfile.objects.create(user=self.user, wallet_balance=Decimal('500.00'), email_verified=True)
        self.asset, _ = TradingAsset.objects.get_or_create(symbol='BTC', defaults=dict(name='Bitcoin', category='crypto', base_price=Decimal('100000')))
        self.client.login(username='qt_user', password='Passw0rd!x')

    def _place(self, direction='up', stake='100', duration='30'):
        with mock.patch('core.views.quote', return_value=(Decimal('100000.00'), Decimal('0'))):
            self.client.post(reverse('option_place'), {'asset_id': self.asset.id, 'direction': direction, 'stake': stake, 'duration': duration})
        return OptionTrade.objects.order_by('-id').first()

    def _settle(self, opt, price):
        opt.expires_at = timezone.now() - timedelta(seconds=1); opt.save()
        with mock.patch('core.accrual.quote', return_value=(Decimal(price), Decimal('0'))):
            accrual.settle_options()
        opt.refresh_from_db(); self.profile.refresh_from_db()

    def test_win_pays_stake_plus_payout(self):
        o = self._place('up'); self.profile.refresh_from_db()
        self.assertEqual(self.profile.wallet_balance, Decimal('400.00'))
        self._settle(o, '100500.00')
        self.assertEqual(o.status, 'won'); self.assertEqual(self.profile.wallet_balance, Decimal('580.00'))   # 400 + 100 + 80%

    def test_loss_keeps_stake(self):
        o = self._place('up'); self._settle(o, '99000.00')
        self.assertEqual(o.status, 'lost'); self.assertEqual(self.profile.wallet_balance, Decimal('400.00'))

    def test_flat_refunds(self):
        o = self._place('down'); self._settle(o, '100000.00')
        self.assertEqual(o.status, 'draw'); self.assertEqual(self.profile.wallet_balance, Decimal('500.00'))

    def test_cannot_bet_more_than_balance_or_bad_timer(self):
        self._place(stake='900'); self.assertEqual(OptionTrade.objects.count(), 0)
        self._place(duration='7'); self.assertEqual(OptionTrade.objects.count(), 0)

    def test_settled_only_once(self):
        o = self._place('up'); self._settle(o, '100500.00')
        accrual.settle_options(); self.profile.refresh_from_db()
        self.assertEqual(self.profile.wallet_balance, Decimal('580.00'))


@override_settings(EMAIL_HOST='smtp.test.invalid')
class TestEmailCodes(TestCase):
    def _last_code(self):
        import re
        return re.search(r'Code: (\d{6})', mail.outbox[-1].body).group(1)

    def test_register_verify_resend_flow(self):
        r = self.client.post(reverse('register'), {
            'full_name': 'Jane Doe', 'username': 'jane', 'email': 'jane@example.com', 'password': 'Str0ng!Pass', 'password_confirm': 'Str0ng!Pass'})
        self.assertRedirects(r, reverse('verify_email'))
        user_mails = [m for m in mail.outbox if 'jane@example.com' in m.to]
        self.assertEqual(len(user_mails), 1)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 302)       # gated until verified
        r = self.client.post(reverse('resend_otp'), {'purpose': 'verify'})              # too soon
        self.assertFalse(r.json()['ok']); self.assertGreater(r.json()['wait'], 0)
        self.client.post(reverse('verify_email'), {'code': '000000'})
        self.assertFalse(User.objects.get(username='jane').profile.email_verified)
        self.client.post(reverse('verify_email'), {'code': self._last_code()})
        self.assertTrue(User.objects.get(username='jane').profile.email_verified)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
        # Welcome email sent after confirming email
        self.assertTrue(any('Welcome Aboard' in m.subject for m in mail.outbox if 'jane@example.com' in m.to))

    def test_resend_after_wait_sends_new_code(self):
        self.client.post(reverse('register'), {'full_name': 'J D', 'username': 'jd', 'email': 'jd@example.com', 'password': 'Str0ng!Pass', 'password_confirm': 'Str0ng!Pass'})
        EmailOTP.objects.update(created_at=timezone.now() - timedelta(minutes=5))
        r = self.client.post(reverse('resend_otp'), {'purpose': 'verify'})
        self.assertTrue(r.json()['ok'])
        user_mails = [m for m in mail.outbox if 'jd@example.com' in m.to]
        self.assertEqual(len(user_mails), 2)

    def test_forgot_and_reset_password(self):
        u = User.objects.create_user('bob', 'bob@example.com', 'Old!Passw0rd'); UserProfile.objects.create(user=u, email_verified=True)
        self.client.post(reverse('forgot_password'), {'identifier': 'bob@example.com'})
        code = self._last_code()
        r = self.client.post(reverse('reset_password'), {'code': '111111', 'new_password': 'Brand!New9pass', 'confirm_password': 'Brand!New9pass'})
        self.assertEqual(r.status_code, 200)
        self.client.post(reverse('reset_password'), {'code': code, 'new_password': 'Brand!New9pass', 'confirm_password': 'Brand!New9pass'})
        self.assertTrue(self.client.login(username='bob', password='Brand!New9pass'))

    def test_unknown_account_gets_same_answer(self):
        r = self.client.post(reverse('forgot_password'), {'identifier': 'nobody@example.com'})
        self.assertRedirects(r, reverse('reset_password')); self.assertEqual(len(mail.outbox), 0)

    def test_sign_in_code_when_enabled(self):
        u = User.objects.create_user('amy', 'amy@example.com', 'Amy!Passw0rd'); UserProfile.objects.create(user=u, email_verified=True, two_factor=True)
        r = self.client.post(reverse('login'), {'identifier': 'amy', 'password': 'Amy!Passw0rd'})
        self.assertRedirects(r, reverse('login_verify'))
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 302)
        self.client.post(reverse('login_verify'), {'code': self._last_code()})
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_code_locks_after_too_many_tries(self):
        u = User.objects.create_user('zed', 'zed@example.com', 'Zed!Passw0rd'); UserProfile.objects.create(user=u)
        otp.send_code(u, 'reset'); good = self._last_code()
        for _ in range(6):
            otp.check_code(u, 'reset', '999999')
        self.assertFalse(otp.check_code(u, 'reset', good))


@override_settings(EMAIL_HOST='smtp.test.invalid')
class TestSettings(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('set_user', 'set@example.com', 'Old!Passw0rd')
        UserProfile.objects.create(user=self.user, email_verified=True)
        self.client.login(username='set_user', password='Old!Passw0rd')

    def test_change_password_needs_current(self):
        self.client.post(reverse('settings_password'), {'current_password': 'wrong', 'new_password': 'Newer!Pass99', 'confirm_password': 'Newer!Pass99'})
        self.user.refresh_from_db(); self.assertTrue(self.user.check_password('Old!Passw0rd'))
        self.client.post(reverse('settings_password'), {'current_password': 'Old!Passw0rd', 'new_password': 'Newer!Pass99', 'confirm_password': 'Newer!Pass99'})
        self.user.refresh_from_db(); self.assertTrue(self.user.check_password('Newer!Pass99'))
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)   # still signed in

    def test_profile_save(self):
        self.client.post(reverse('settings_profile'), {'first_name': 'Sam', 'last_name': 'Lee', 'phone': '+1 555', 'country': 'Canada'})
        self.user.refresh_from_db(); self.assertEqual(self.user.first_name, 'Sam'); self.assertEqual(self.user.profile.country, 'Canada')
        self.assertFalse(self.user.profile.email_notifications)

    def test_admin_cannot_double_approve_deposit(self):
        admin = User.objects.create_user('adm', 'adm@example.com', 'Adm!Passw0rd', is_staff=True); UserProfile.objects.create(user=admin)
        dep = DepositRequest.objects.create(user=self.user, method='BANK_WIRE', amount=Decimal('100'))
        self.client.login(username='adm', password='Adm!Passw0rd')
        url = reverse('admin_deposit_action', kwargs={'deposit_id': dep.id, 'action': 'approve'})
        self.client.post(url); self.client.post(url)
        self.assertEqual(UserProfile.objects.get(user=self.user).wallet_balance, Decimal('100.00'))


class TestSeparateAdminLogin(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user('boss', 'boss@example.com', 'Boss!Passw0rd', is_staff=True)
        UserProfile.objects.create(user=self.staff, email_verified=True)
        self.inv = User.objects.create_user('client', 'client@example.com', 'Client!Passw0rd')
        UserProfile.objects.create(user=self.inv, email_verified=True)

    def test_console_needs_admin_login(self):
        r = self.client.get('/management/')
        self.assertEqual(r.status_code, 302); self.assertTrue(r['Location'].startswith('/management/login/'))

    def test_investor_cannot_use_admin_login_or_console(self):
        r = self.client.post(reverse('admin_login'), {'identifier': 'client', 'password': 'Client!Passw0rd'})
        self.assertEqual(r.status_code, 200); self.assertNotIn('_auth_user_id', self.client.session)
        self.client.login(username='client', password='Client!Passw0rd')
        self.assertEqual(self.client.get('/management/').status_code, 302)

    def test_staff_cannot_use_investor_login(self):
        r = self.client.post(reverse('login'), {'identifier': 'boss', 'password': 'Boss!Passw0rd'})
        self.assertEqual(r.status_code, 200); self.assertNotIn('_auth_user_id', self.client.session)

    def test_staff_admin_login_works_and_logout_returns_to_admin_login(self):
        r = self.client.post(reverse('admin_login'), {'identifier': 'boss', 'password': 'Boss!Passw0rd'})
        self.assertRedirects(r, reverse('admin_management'))
        self.assertEqual(self.client.get('/management/').status_code, 200)
        self.assertRedirects(self.client.get(reverse('admin_logout')), reverse('admin_login'))

    def test_admin_login_locks_after_five_bad_tries(self):
        from django.core.cache import cache
        cache.clear()
        for _ in range(5):
            self.client.post(reverse('admin_login'), {'identifier': 'boss', 'password': 'nope'})
        r = self.client.post(reverse('admin_login'), {'identifier': 'boss', 'password': 'Boss!Passw0rd'})
        self.assertEqual(r.status_code, 429)
        cache.clear()

    def test_crypto_sector_listed_on_home(self):
        InvestmentArea.objects.create(name='Digital Assets & Crypto', slug='digital-assets-crypto', tagline='x', description='x', icon='bitcoin-sign')
        self.assertContains(self.client.get('/'), 'Digital Assets &amp; Crypto')

    def test_admin_save_email_settings_and_test_email(self):
        self.client.post(reverse('admin_login'), {'identifier': 'boss', 'password': 'Boss!Passw0rd'})
        # Save email settings
        r = self.client.post(reverse('admin_save_email_settings'), {
            'mailtrap_api_token': 'mt_test_token_12345678',
            'sender_email': 'Elvarion Holdings <support@elvarionholdings.com>',
            'admin_email': 'support@elvarionholdings.com',
            'require_email_verification': '1'
        })
        self.assertRedirects(r, '/management/#email')
        cs = CompanySetting.get_settings()
        self.assertEqual(cs.mailtrap_api_token, 'mt_test_token_12345678')
        self.assertEqual(cs.sender_email, 'Elvarion Holdings <support@elvarionholdings.com>')
        self.assertEqual(cs.admin_email, 'support@elvarionholdings.com')
        self.assertTrue(cs.require_email_verification)
        # Send live test email (must not crash on removed get_resend_api_key)
        r = self.client.post(reverse('admin_send_test_email'), {'test_email': 'boss@example.com'})
        self.assertRedirects(r, '/management/#email')
        self.assertTrue(any('Email Delivery Test' in m.subject for m in mail.outbox))


class TestInvestmentTerms(TestCase):
    """Plans pay a monthly rate; the investor picks 1, 3, 6 or 12 months."""

    def setUp(self):
        self.user = User.objects.create_user('term_user', 't@example.com', 'Passw0rd!x')
        self.profile = UserProfile.objects.create(user=self.user, wallet_balance=Decimal('10000.00'), email_verified=True)
        area = InvestmentArea.objects.create(name='T', slug='t')
        self.plan = InvestmentPlan.objects.create(area=area, title='Monthly 5%', roi_percentage=Decimal('5.00'),
                                                  min_deposit=Decimal('100'), max_deposit=Decimal('9000'))
        self.client.force_login(self.user)

    def test_each_term_prices_correctly(self):
        for term, total_pct in ((1, 5), (3, 15), (6, 30), (12, 60)):
            self.client.post('/invest/', {'plan_id': self.plan.id, 'amount': '1000', 'term': str(term)})
            inv = UserInvestment.objects.filter(user=self.user).order_by('-id').first()
            self.assertEqual(inv.term_months, term)
            self.assertEqual(inv.total_projected_roi, Decimal(1000 * total_pct) / 100)
            self.assertEqual((inv.end_date - inv.start_date).days, 30 * term)

    def test_invalid_term_rejected(self):
        for bad in ('', '2', '30', 'abc'):
            self.client.post('/invest/', {'plan_id': self.plan.id, 'amount': '1000', 'term': bad})
        self.assertEqual(UserInvestment.objects.filter(user=self.user).count(), 0)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.wallet_balance, Decimal('10000.00'))

    def test_plan_terms_property(self):
        self.assertEqual([t['months'] for t in self.plan.terms], [1, 3, 6, 12])
        self.assertEqual(self.plan.terms[3]['total_pct'], Decimal('60.00'))


class TestDepositOptions(TestCase):
    """The admin switches each deposit method on or off; off options are grayed out and refused."""

    def setUp(self):
        self.user = User.objects.create_user('frz', 'f@example.com', 'Passw0rd!x')
        UserProfile.objects.create(user=self.user, wallet_balance=Decimal('0'), email_verified=True)
        self.staff = User.objects.create_user('boss', 'b@example.com', 'Passw0rd!x', is_staff=True)
        UserProfile.objects.create(user=self.staff, email_verified=True)
        self.client.force_login(self.user)

    def _post(self, method):
        return self.client.post('/deposit/', {'amount': '500', 'method': method, 'proof_hash': 'ref123'})

    def test_bank_needs_investor_bank_details(self):
        cs = CompanySetting.get_settings()
        self.assertEqual(cs.disabled_methods, [])
        self._post('BANK_WIRE')   # no bank details -> refused
        self.assertEqual(DepositRequest.objects.filter(user=self.user).count(), 0)
        r = self.client.post('/deposit/', {'amount': '500', 'method': 'BANK_WIRE', 'proof_hash': 'ref9',
                                           'bank_name': 'GT', 'account_name': 'J Doe', 'account_number': '0123456789'})
        d = DepositRequest.objects.get(user=self.user)
        self.assertIn('0123456789', d.proof_hash)
        self._post('USDT_TRC20')
        self.assertEqual(DepositRequest.objects.filter(user=self.user).count(), 2)

    def test_only_enabled_method_works_and_others_grayed(self):
        cs = CompanySetting.get_settings()
        cs.disabled_deposit_methods = ','.join(k for k, _ in DepositRequest.METHOD_CHOICES if k != 'USDT_TRC20')
        cs.save()
        self._post('BANK_WIRE'); self.assertEqual(DepositRequest.objects.count(), 0)
        self._post('USDT_TRC20'); self.assertEqual(DepositRequest.objects.count(), 1)
        html = self.client.get('/dashboard/').content.decode()
        self.assertIn('data-gw="BANK_WIRE"', html)
        self.assertRegex(html, r'crypto-tab-card disabled" data-gw="BANK_WIRE"')
        self.assertNotRegex(html, r'crypto-tab-card disabled" data-gw="USDT_TRC20"')

    def test_admin_switches_options(self):
        self.client.force_login(self.staff)
        self.client.post('/management/deposit-options/', {'enabled': ['BANK_WIRE', 'ZELLE']})
        cs = CompanySetting.get_settings()
        self.assertTrue(cs.deposit_method_enabled('BANK_WIRE'))
        self.assertFalse(cs.deposit_method_enabled('BTC'))
        self.client.force_login(self.user)
        self.client.post('/management/deposit-options/', {'enabled': ['BTC']})
        self.assertFalse(CompanySetting.get_settings().deposit_method_enabled('BTC'))


class TestAdminInvestorTools(TestCase):
    def setUp(self):
        self.inv = User.objects.create_user('victim', 'v@example.com', 'Passw0rd!x')
        UserProfile.objects.create(user=self.inv, wallet_balance=Decimal('250'), email_verified=True, phone='+1555')
        self.staff = User.objects.create_user('boss2', 'b2@example.com', 'Passw0rd!x', is_staff=True)
        UserProfile.objects.create(user=self.staff, email_verified=True)

    def test_details_staff_only(self):
        url = f'/management/users/{self.inv.id}/detail/'
        self.client.force_login(self.inv)
        self.assertNotEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.staff)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['username'], 'victim')
        self.assertEqual(r.json()['wallet'], '250.00')

    def test_delete_user_removes_records(self):
        self.client.force_login(self.staff)
        self.client.post(f'/management/user/{self.inv.id}/delete/')
        self.assertFalse(User.objects.filter(id=self.inv.id).exists())
        self.assertFalse(UserProfile.objects.filter(user_id=self.inv.id).exists())

    def test_cannot_delete_self_or_staff_or_as_investor(self):
        self.client.force_login(self.staff)
        self.client.post(f'/management/user/{self.staff.id}/delete/')
        self.assertTrue(User.objects.filter(id=self.staff.id).exists())
        other = User.objects.create_user('boss3', 'b3@example.com', 'Passw0rd!x', is_staff=True)
        UserProfile.objects.create(user=other, email_verified=True)
        self.client.post(f'/management/user/{other.id}/delete/')
        self.assertTrue(User.objects.filter(id=other.id).exists())
        self.client.force_login(self.inv)
        self.client.post(f'/management/user/{self.staff.id}/delete/')
        self.assertTrue(User.objects.filter(id=self.staff.id).exists())

    def test_investor_sees_own_photo_not_others(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        png = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
               b'\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa0\x00\x00\x00\x00IEND\xaeB`\x82')
        dep = DepositRequest.objects.create(user=self.inv, amount=Decimal('10'), method='BTC',
                                            receipt_image=SimpleUploadedFile('p.png', png, content_type='image/png'))
        self.client.force_login(self.inv)
        self.assertEqual(self.client.get(dep.receipt_image.url).status_code, 200)
        other = User.objects.create_user('nosy', 'n@example.com', 'Passw0rd!x')
        UserProfile.objects.create(user=other, email_verified=True)
        self.client.force_login(other)
        self.assertEqual(self.client.get(dep.receipt_image.url).status_code, 404)



class TestDatabaseUploads(TestCase):
    """Receipts live in the database and only staff can open them."""

    def setUp(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.inv = User.objects.create_user('upl', 'u@example.com', 'Passw0rd!x')
        self.staff = User.objects.create_user('stf', 's@example.com', 'Passw0rd!x', is_staff=True)
        UserProfile.objects.create(user=self.inv, email_verified=True)
        UserProfile.objects.create(user=self.staff, email_verified=True)
        png = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
               b'\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa0\x00\x00\x00\x00IEND\xaeB`\x82')
        self.png = png
        self.dep = DepositRequest.objects.create(user=self.inv, amount=Decimal('100'), method='BANK_WIRE',
                                                 receipt_image=SimpleUploadedFile('proof.png', png, content_type='image/png'))

    def test_receipt_stored_in_db_and_staff_can_open(self):
        self.assertTrue(self.dep.receipt_image.name.startswith('receipts/'))
        self.client.force_login(self.staff)
        r = self.client.get(self.dep.receipt_image.url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content, self.png)

    def test_investor_and_anonymous_cannot_open(self):
        url = self.dep.receipt_image.url
        self.assertEqual(self.client.get(url).status_code, 302)
        other = User.objects.create_user('other_inv', 'o@example.com', 'Passw0rd!x')
        UserProfile.objects.create(user=other, email_verified=True)
        self.client.force_login(other)
        self.assertEqual(self.client.get(url).status_code, 404)


class TestRetiredMethods(TestCase):
    def test_venmo_cashapp_wise_not_accepted_or_shown(self):
        u = User.objects.create_user('rt', 'r@example.com', 'Passw0rd!x')
        UserProfile.objects.create(user=u, email_verified=True)
        self.client.force_login(u)
        cs = CompanySetting.get_settings(); cs.disabled_deposit_methods = ''; cs.save()
        for m in ('VENMO', 'CASHAPP', 'WISE'):
            self.client.post('/deposit/', {'amount': '500', 'method': m, 'proof_hash': 'x'})
        self.assertEqual(DepositRequest.objects.count(), 0)
        html = self.client.get('/dashboard/').content.decode()
        for m in ('VENMO', 'CASHAPP', 'WISE'):
            self.assertNotIn('data-gw="%s"' % m, html)


class TestQrCodes(TestCase):
    PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
           b'\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82')

    def test_admin_uploads_qr_and_investor_sees_it(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        staff = User.objects.create_user('qs', 'q@example.com', 'Passw0rd!x', is_staff=True)
        UserProfile.objects.create(user=staff, email_verified=True)
        inv = User.objects.create_user('qi', 'qi@example.com', 'Passw0rd!x')
        UserProfile.objects.create(user=inv, email_verified=True)
        self.client.force_login(staff)
        self.client.post('/management/settings/save/', {'qr_USDT_TRC20': SimpleUploadedFile('q.png', self.PNG, content_type='image/png')})
        url = CompanySetting.get_settings().qr_urls['USDT_TRC20']
        self.assertTrue(url.startswith('/media/qr/'))
        self.client.post('/management/settings/save/', {'qr_BTC': SimpleUploadedFile('q.exe', b'x', content_type='application/octet-stream')})
        self.assertNotIn('BTC', CompanySetting.get_settings().qr_urls)
        self.client.force_login(inv)
        self.assertIn(url, self.client.get('/dashboard/').content.decode())
        self.assertEqual(self.client.get(url).status_code, 200)


class TestProfilePhoto(TestCase):
    def test_investor_uploads_and_removes_photo(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        u = User.objects.create_user('ph', 'ph@example.com', 'Passw0rd!x')
        UserProfile.objects.create(user=u, email_verified=True)
        self.client.force_login(u)
        self.client.post('/settings/photo/', {'avatar': SimpleUploadedFile('me.png', TestQrCodes.PNG, content_type='image/png')})
        u.profile.refresh_from_db()
        self.assertTrue(u.profile.avatar)
        url = '/media/' + u.profile.avatar.name
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertIn(url, self.client.get('/dashboard/').content.decode())
        self.client.post('/settings/photo/', {'avatar': SimpleUploadedFile('x.exe', b'x', content_type='application/octet-stream')})
        self.client.post('/settings/photo/', {'remove': '1'})
        u.profile.refresh_from_db()
        self.assertFalse(u.profile.avatar)


class TestBankWithdrawalComingSoon(TestCase):
    def test_bank_withdrawal_refused(self):
        u = User.objects.create_user('bw', 'bw@example.com', 'Passw0rd!x')
        UserProfile.objects.create(user=u, wallet_balance=Decimal('1000'), email_verified=True)
        self.client.force_login(u)
        self.client.post('/withdraw/', {'amount': '100', 'payout_method': 'Bank Transfer', 'bank_name': 'X', 'account_name': 'Y', 'account_number': '1'})
        from core.models import WithdrawalRequest
        self.assertEqual(WithdrawalRequest.objects.filter(user=u).count(), 0)
        self.assertIn('coming soon', self.client.get('/dashboard/').content.decode().lower())


class TestWithdrawalApps(TestCase):
    def test_venmo_withdrawal_ok_bank_not(self):
        from core.models import WithdrawalRequest
        u = User.objects.create_user('wa', 'wa@example.com', 'Passw0rd!x')
        UserProfile.objects.create(user=u, wallet_balance=Decimal('1000'), email_verified=True)
        self.client.force_login(u)
        self.client.post('/withdraw/', {'amount': '100', 'payout_method': 'Venmo', 'app_handle': '@me'})
        self.assertEqual(WithdrawalRequest.objects.filter(user=u).count(), 1)
        self.client.post('/withdraw/', {'amount': '100', 'payout_method': 'Bank Transfer', 'bank_name': 'X', 'account_name': 'Y', 'account_number': '1'})
        self.assertEqual(WithdrawalRequest.objects.filter(user=u).count(), 1)


@override_settings(EMAIL_HOST='smtp.test.invalid')
class TestEmailFlows(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('adm2', 'adm2@example.com', 'Adm!Passw0rd', is_staff=True)
        UserProfile.objects.create(user=self.admin, email_verified=True)
        self.inv = User.objects.create_user('inv2', 'inv2@example.com', 'Inv!Passw0rd', first_name='Alex')
        self.profile = UserProfile.objects.create(user=self.inv, email_verified=True, wallet_balance=Decimal('5000.00'))

    def test_relative_cta_url_expanded_and_logged(self):
        from mailer.models import EmailLog
        otp.notify_admin('Test Alert', 'Check this out', cta_url='/management/#deposits')
        self.assertEqual(len(mail.outbox), 1)
        html = mail.outbox[0].alternatives[0][0]
        self.assertIn('https://elvarionholdings.com/management/#deposits', html)
        self.assertTrue(EmailLog.objects.filter(subject__contains='Test Alert', status='sent').exists())

    def test_otp_log_redacts_code(self):
        from mailer.models import EmailLog
        ok, _w, _m = otp.send_code(self.inv, 'verify')
        self.assertTrue(ok)
        import re
        code = re.search(r'Code: (\d{6})', mail.outbox[-1].body).group(1)
        log = EmailLog.objects.filter(to_address='inv2@example.com', sent_by='otp:verify').first()
        self.assertIsNotNone(log)
        self.assertNotIn(code, log.body_text)
        self.assertNotIn(code, log.body_html)

    def test_send_test_email_fails_when_unconfigured(self):
        with override_settings(EMAIL_HOST='', MAILTRAP_API_TOKEN=''):
            cs = CompanySetting.get_settings()
            cs.mailtrap_api_token = ''
            cs.smtp_host = ''
            cs.save()
            with self.assertRaises(ValueError):
                otp.send_test_email('inv2@example.com')

    def test_loan_and_kyc_reject_notifications(self):
        from core.models import KYCSubmission, LoanApplication, LoanTierCriteria
        self.client.login(username='adm2', password='Adm!Passw0rd')
        tier = LoanTierCriteria.objects.create(tier_name='Bronze', min_deposit_required=Decimal('0'), min_loan_amount=Decimal('100'), max_loan_amount=Decimal('5000'))
        loan = LoanApplication.objects.create(
            user=self.inv, tier=tier, amount_requested=Decimal('1000'), term_months=6,
            monthly_interest_rate=Decimal('2.0'), total_interest=Decimal('120'),
            total_repayable=Decimal('1120'), monthly_installment=Decimal('186.67'),
        )
        self.client.post(reverse('admin_loan_action', kwargs={'loan_id': loan.id, 'action': 'approve'}))
        self.assertTrue(any('Loan Approved' in m.subject for m in mail.outbox if 'inv2@example.com' in m.to))

        kyc = KYCSubmission.objects.create(
            user=self.inv, full_legal_name='Alex Doe', date_of_birth='1990-01-01',
            residential_address='1 Main St', city='New York', postal_code='10001',
            country='United States', id_type='passport', id_number='P123',
        )
        self.client.post(reverse('admin_kyc_action', kwargs={'submission_id': kyc.id, 'action': 'reject'}), {'admin_notes': 'Blurry photo'})
        self.assertTrue(any('Identity Verification Declined' in m.subject for m in mail.outbox if 'inv2@example.com' in m.to))

    def test_mailer_smtp_fallback(self):
        from mailer.sender import send_email
        cs = CompanySetting.get_settings()
        cs.mailtrap_api_token = ''
        cs.save()
        log = send_email('inv2@example.com', 'SMTP Test', '<p>Hello SMTP</p>')
        self.assertEqual(log.status, 'sent')
        self.assertEqual(log.message_id, 'smtp')
        self.assertTrue(any('SMTP Test' in m.subject for m in mail.outbox))
