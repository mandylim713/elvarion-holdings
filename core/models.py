import uuid
from decimal import Decimal
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from datetime import timedelta

class UserProfile(models.Model):
    KYC_CHOICES = (
        ('unverified', 'Unverified'),
        ('pending', 'Pending Verification'),
        ('verified', 'Verified Tier-1'),
    )
    ACCOUNT_TYPES = (
        ('individual', 'Individual Accredited Investor'),
        ('corporate', 'Corporate / Institutional Entity'),
        ('trust', 'Family Office & Heritage Trust'),
    )
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    account_type = models.CharField(max_length=30, choices=ACCOUNT_TYPES, default='individual')
    phone = models.CharField(max_length=30, blank=True, default='')
    country = models.CharField(max_length=100, blank=True, default='United States')
    avatar = models.ImageField(upload_to='avatars/', blank=True, null=True)
    
    # Financial Balances
    wallet_balance = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal('0.00'))
    loan_balance = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal('0.00'))
    total_deposited = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal('0.00'))
    total_withdrawn = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal('0.00'))
    total_roi_earned = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal('0.00'))
    
    kyc_status = models.CharField(max_length=20, choices=KYC_CHOICES, default='unverified')
    email_verified = models.BooleanField(default=False)
    two_factor = models.BooleanField(default=False, help_text='Ask for an emailed code at every sign-in')
    email_notifications = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.username} Profile (${self.wallet_balance:,.2f})"

    def get_eligible_loan_tier(self):
        """Calculates highest loan tier the user qualifies for based on cumulative deposits"""
        return LoanTierCriteria.objects.filter(
            is_active=True,
            min_deposit_required__lte=self.total_deposited
        ).order_by('-min_deposit_required').first()

    def get_all_eligible_tiers(self):
        return LoanTierCriteria.objects.filter(
            is_active=True,
            min_deposit_required__lte=self.total_deposited
        ).order_by('min_deposit_required')

    def get_next_loan_tier(self):
        """Returns the next tier to unlock if any"""
        return LoanTierCriteria.objects.filter(
            is_active=True,
            min_deposit_required__gt=self.total_deposited
        ).order_by('min_deposit_required').first()


class InvestmentArea(models.Model):
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120, unique=True)
    tagline = models.CharField(max_length=255)
    description = models.TextField()
    icon = models.CharField(max_length=50, default='chart-line', help_text='Icon identifier e.g. building, coins, shield-alt, chart-pie')
    hero_image = models.CharField(max_length=255, blank=True, default='')
    risk_level = models.CharField(max_length=50, default='Low - Moderate')
    expected_roi_range = models.CharField(max_length=60, default='8% - 35%')
    order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


class InvestmentPlan(models.Model):
    DURATION_UNITS = (
        ('daily', 'Daily'),
        ('weekly', 'Weekly'),
        ('monthly', 'Monthly'),
        ('yearly', 'Yearly'),
    )
    area = models.ForeignKey(InvestmentArea, on_delete=models.CASCADE, related_name='plans')
    title = models.CharField(max_length=150)
    min_deposit = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('1000.00'))
    max_deposit = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('100000.00'))
    roi_percentage = models.DecimalField(max_digits=7, decimal_places=2, help_text='ROI percentage e.g. 5.5 for 5.5%')
    duration_unit = models.CharField(max_length=20, choices=DURATION_UNITS, default='monthly')
    duration_count = models.PositiveIntegerField(default=1, help_text='Number of duration units (e.g., 30 daily, 12 weekly, 6 monthly, 1 yearly)')
    capital_returned = models.BooleanField(default=True, help_text='Return initial capital at end of cycle')
    description = models.TextField(blank=True)
    features_list = models.TextField(blank=True, help_text='Newline-separated feature bullet points')
    badge = models.CharField(max_length=50, blank=True, default='POPULAR')
    is_featured = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['area', 'min_deposit']

    def __str__(self):
        return f"{self.title} ({self.area.name} - {self.roi_percentage}% {self.duration_unit.capitalize()})"

    @property
    def total_duration_seconds(self):
        """Converts duration to seconds for high-precision live ticking"""
        if self.duration_unit == 'daily':
            return self.duration_count * 86400
        elif self.duration_unit == 'weekly':
            return self.duration_count * 7 * 86400
        elif self.duration_unit == 'monthly':
            return self.duration_count * 30 * 86400
        elif self.duration_unit == 'yearly':
            return self.duration_count * 365 * 86400
        return 86400

    @property
    def total_expected_roi(self):
        """Total ROI percentage over the longest term (12 months)"""
        return self.roi_percentage * 12

    # Every plan is priced as a monthly rate and offered in these terms (months).
    TERM_MONTHS = (1, 3, 6, 12)

    @property
    def terms(self):
        out = []
        for m in self.TERM_MONTHS:
            out.append({'months': m,
                        'label': '1 month' if m == 1 else ('1 year' if m == 12 else f'{m} months'),
                        'total_pct': self.roi_percentage * m})
        return out


class UserInvestment(models.Model):
    STATUS_CHOICES = (
        ('active', 'Active (Reading Live)'),
        ('paused', 'Paused'),
        ('completed', 'Completed & Matured'),
        ('cancelled', 'Cancelled'),
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='investments')
    plan = models.ForeignKey(InvestmentPlan, on_delete=models.PROTECT, related_name='user_investments')
    reference_id = models.CharField(max_length=64, unique=True, default=uuid.uuid4)
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    start_date = models.DateTimeField(default=timezone.now)
    end_date = models.DateTimeField()
    last_roi_update = models.DateTimeField(default=timezone.now)
    accumulated_roi = models.DecimalField(max_digits=16, decimal_places=4, default=Decimal('0.0000'))
    total_projected_roi = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0.00'))
    term_months = models.PositiveSmallIntegerField(default=0, help_text='Chosen term: 1, 3, 6 or 12 months')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user.username} - {self.plan.title} (${self.amount:,.2f})"

    def save(self, *args, **kwargs):
        if not self.end_date:
            duration_secs = self.term_months * 30 * 86400 if self.term_months else self.plan.total_duration_seconds
            self.end_date = self.start_date + timedelta(seconds=duration_secs)
        if not self.total_projected_roi:
            if self.term_months:
                total_pct = (self.plan.roi_percentage * self.term_months) / Decimal('100.0')
            else:
                total_pct = (self.plan.roi_percentage * self.plan.duration_count) / Decimal('100.0')
            self.total_projected_roi = self.amount * total_pct
        super().save(*args, **kwargs)

    @property
    def term_label(self):
        m = self.term_months
        if not m:
            return f"{self.plan.duration_count} {self.plan.get_duration_unit_display()}"
        return '1 month' if m == 1 else ('1 year' if m == 12 else f'{m} months')

    def get_realtime_accrued_roi(self):
        """Calculates exact accrued ROI up to the current second"""
        if self.status != 'active':
            return float(self.accumulated_roi)
        now = timezone.now()
        if now >= self.end_date:
            return float(self.total_projected_roi)
        elapsed = (now - self.start_date).total_seconds()
        total_secs = (self.end_date - self.start_date).total_seconds()
        if total_secs <= 0:
            return 0.0
        fraction = min(1.0, max(0.0, elapsed / total_secs))
        return float(self.total_projected_roi) * fraction

    def get_progress_percentage(self):
        now = timezone.now()
        if now >= self.end_date:
            return 100.0
        elapsed = (now - self.start_date).total_seconds()
        total_secs = (self.end_date - self.start_date).total_seconds()
        if total_secs <= 0:
            return 0.0
        return min(100.0, max(0.0, (elapsed / total_secs) * 100.0))


class LoanTierCriteria(models.Model):
    """
    Admin-configured criteria: deposit threshold qualifies for loan range
    E.g.:
    $25k deposit -> $300k - $799k
    $50k deposit -> $800k - $1M
    $100k deposit -> $2M - $4.99M
    $150k deposit -> $5M
    """
    tier_name = models.CharField(max_length=100)
    min_deposit_required = models.DecimalField(max_digits=14, decimal_places=2, help_text='Cumulative deposit needed to unlock')
    min_loan_amount = models.DecimalField(max_digits=16, decimal_places=2)
    max_loan_amount = models.DecimalField(max_digits=16, decimal_places=2)
    badge = models.CharField(max_length=50, default='TIER 1')
    perks_description = models.TextField(blank=True, help_text='Privileges and terms included')
    order = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['min_deposit_required']

    def __str__(self):
        return f"{self.tier_name}: Dep ${self.min_deposit_required:,.0f}+ -> Loan ${self.min_loan_amount:,.0f} - ${self.max_loan_amount:,.0f}"


class LoanTermConfig(models.Model):
    """
    Admin-configured loan terms:
    - 6 months repayment: 0.5% interest per month
    - 12 months repayment: 1.0% interest per month
    """
    term_months = models.PositiveIntegerField(unique=True, help_text='Duration in months, e.g. 6 or 12')
    monthly_interest_rate = models.DecimalField(max_digits=5, decimal_places=2, help_text='Monthly interest rate in %, e.g. 0.5 or 1.0')
    label = models.CharField(max_length=100, default='Standard Plan')
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['term_months']

    def __str__(self):
        return f"{self.term_months} Months ({self.monthly_interest_rate}% / month)"

    @property
    def total_interest_rate(self):
        return self.monthly_interest_rate * self.term_months


class LoanApplication(models.Model):
    STATUS_CHOICES = (
        ('pending', 'Under Review'),
        ('approved', 'Approved & Disbursed'),
        ('rejected', 'Declined'),
        ('active', 'Active Repayment'),
        ('completed', 'Fully Repaid'),
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='loans')
    loan_reference = models.CharField(max_length=64, unique=True, default=uuid.uuid4)
    tier = models.ForeignKey(LoanTierCriteria, on_delete=models.SET_NULL, null=True, blank=True)
    term_months = models.PositiveIntegerField(default=6)
    monthly_interest_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.50'))
    
    amount_requested = models.DecimalField(max_digits=16, decimal_places=2)
    total_interest = models.DecimalField(max_digits=16, decimal_places=2)
    total_repayable = models.DecimalField(max_digits=16, decimal_places=2)
    monthly_installment = models.DecimalField(max_digits=16, decimal_places=2)
    total_repaid = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0.00'))
    
    purpose = models.CharField(max_length=255, default='Portfolio Liquidity & Expansion')
    collateral_note = models.TextField(blank=True, help_text='Secured against investor asset portfolio')
    
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    admin_notes = models.TextField(blank=True, default='')
    disbursed_to_wallet = models.BooleanField(default=False)
    
    applied_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    disbursed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-applied_at']

    def __str__(self):
        return f"Loan {self.loan_reference[:8]} - {self.user.username} (${self.amount_requested:,.2f}) [{self.status}]"

    def calculate_loan_breakdown(self):
        """Calculates exact interest, repayable amount and monthly installment"""
        # total interest = principal * (rate/100) * months
        self.total_interest = self.amount_requested * (self.monthly_interest_rate / Decimal('100.0')) * Decimal(self.term_months)
        self.total_repayable = self.amount_requested + self.total_interest
        self.monthly_installment = self.total_repayable / Decimal(self.term_months)


class DepositRequest(models.Model):
    METHOD_CHOICES = (
        ('BTC', 'Bitcoin (BTC)'),
        ('USDT_TRC20', 'USDT (TRC-20)'),
        ('USDT_ERC20', 'USDT (ERC-20)'),
        ('ETH', 'Ethereum (ETH)'),
        ('BANK_WIRE', 'Bank Transfer'),
        ('ZELLE', 'Zelle'),
        ('PAYPAL', 'PayPal'),
        ('VENMO', 'Venmo'),
        ('CASHAPP', 'Cash App'),
        ('WISE', 'Wise'),
    )
    RETIRED = ('VENMO', 'CASHAPP', 'WISE')  # no longer offered; kept so old deposits still display
    STATUS_CHOICES = (
        ('pending', 'Pending Verification'),
        ('approved', 'Approved & Credited'),
        ('rejected', 'Declined'),
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='deposits')
    reference_id = models.CharField(max_length=64, unique=True, default=uuid.uuid4)
    method = models.CharField(max_length=25, choices=METHOD_CHOICES)
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    proof_hash = models.CharField(max_length=255, blank=True, help_text='TxID or Bank Transfer Reference')
    receipt_image = models.ImageField(upload_to='receipts/', blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    admin_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Deposit ${self.amount:,.2f} ({self.method}) by {self.user.username} [{self.status}]"


class WithdrawalRequest(models.Model):
    STATUS_CHOICES = (
        ('pending', 'Pending Approval'),
        ('approved', 'Approved & Dispatched'),
        ('rejected', 'Declined'),
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='withdrawals')
    reference_id = models.CharField(max_length=64, unique=True, default=uuid.uuid4)
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    payout_method = models.CharField(max_length=50)
    destination_details = models.TextField(help_text='Crypto Wallet Address or Bank details')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    admin_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Withdrawal ${self.amount:,.2f} by {self.user.username} [{self.status}]"


class Transaction(models.Model):
    TYPE_CHOICES = (
        ('deposit', 'Wallet Deposit'),
        ('investment', 'Investment Allocation'),
        ('roi_payout', 'ROI Profit Accrual'),
        ('loan_disbursement', 'Loan Disbursement'),
        ('loan_repayment', 'Loan Repayment'),
        ('withdrawal', 'Withdrawal Request'),
        ('trade', 'Market Trade'),
        ('option', 'Quick Trade'),
        ('capital_return', 'Capital Returned'),
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='transactions')
    txn_type = models.CharField(max_length=30, choices=TYPE_CHOICES)
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    reference = models.CharField(max_length=64, unique=True, default=uuid.uuid4)
    description = models.CharField(max_length=255)
    is_credit = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        prefix = "+" if self.is_credit else "-"
        return f"{self.user.username}: {prefix}${self.amount:,.2f} ({self.get_txn_type_display()})"


class CompanySetting(models.Model):
    site_name = models.CharField(max_length=100, default='Elvarion Holdings')
    domain = models.CharField(max_length=100, default='elvarionholdings.com')
    support_email = models.CharField(max_length=100, default='support@elvarionholdings.com')
    corporate_address = models.CharField(max_length=255, default='One World Trade Center, Suite 8500, New York, NY 10007')
    
    # Hybrid Deposit Gateways
    btc_wallet_address = models.CharField(max_length=120, default='bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh')
    usdt_trc20_address = models.CharField(max_length=120, default='TYDzsYUEpvnYmQk4zGP9sWWcTEd3GLGVbC')
    usdt_erc20_address = models.CharField(max_length=120, default='0x71C8360f3E242cfE31FaD5598585483f982D19a5')
    eth_wallet_address = models.CharField(max_length=120, default='0x71C8360f3E242cfE31FaD5598585483f982D19a5')
    
    # Bank Wire Coordinates
    bank_name = models.CharField(max_length=120, default='JPMorgan Chase Private Bank')
    bank_account_name = models.CharField(max_length=150, default='Elvarion Holdings Private Wealth Ltd')
    bank_account_number = models.CharField(max_length=50, default='984028491823')
    bank_routing_swift = models.CharField(max_length=50, default='CHASUS33XXX / ABA 021000021')

    # Payment apps (set your own handles in the admin console > Payment details)
    zelle_email = models.CharField(max_length=120, default='payments@elvarionholdings.com')
    zelle_name = models.CharField(max_length=120, default='Elvarion Holdings Private Wealth Ltd')
    paypal_email = models.CharField(max_length=120, default='payments@elvarionholdings.com')
    venmo_handle = models.CharField(max_length=80, default='@ElvarionHoldings')
    cashapp_tag = models.CharField(max_length=80, default='$ElvarionHoldings')
    wise_email = models.CharField(max_length=120, default='payments@elvarionholdings.com')

    # Email & Mailing System Configuration (Mailtrap & SMTP)
    mailtrap_api_token = models.CharField(max_length=150, blank=True, default='', help_text='Mailtrap Sending API Token')
    sender_email = models.CharField(max_length=150, blank=True, default='Elvarion Holdings <support@elvarionholdings.com>', help_text='Sender address (must use verified domain in Mailtrap)')
    admin_email = models.CharField(max_length=150, blank=True, default='support@elvarionholdings.com', help_text='Email address to receive platform administrator notifications')
    smtp_host = models.CharField(max_length=120, blank=True, default='')
    smtp_port = models.PositiveIntegerField(default=587)
    smtp_user = models.CharField(max_length=120, blank=True, default='')
    smtp_password = models.CharField(max_length=120, blank=True, default='')
    smtp_use_tls = models.BooleanField(default=True)

    # Platform behaviour
    use_live_prices = models.BooleanField(default=True, help_text='Pull real market prices when the feed is reachable')
    disabled_deposit_methods = models.TextField(blank=True, default='',
                                                help_text='Comma-separated deposit methods the admin has switched off (shown grayed out to investors)')
    qr_codes = models.JSONField(default=dict, blank=True, help_text='Uploaded QR code image per payment method (key -> stored file name)')
    deposits_frozen = models.BooleanField(default=False, help_text='When on, investors cannot submit any deposit (bank transfer, cash apps, crypto)')
    require_email_verification = models.BooleanField(default=True, help_text='New investors must confirm their email with a code (only enforced when email sending is set up)')
    option_payout_pct = models.PositiveSmallIntegerField(default=80, help_text='Quick Trade payout on a winning trade, in percent')
    option_min_stake = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('10.00'))
    last_cron_run = models.DateTimeField(null=True, blank=True)

    @property
    def disabled_methods(self):
        active = [k for k, _ in DepositRequest.METHOD_CHOICES if k not in DepositRequest.RETIRED]
        if self.deposits_frozen:
            return active
        return [m.strip() for m in (self.disabled_deposit_methods or '').split(',') if m.strip() and m.strip() not in DepositRequest.RETIRED]

    @property
    def all_deposits_disabled(self):
        return len(self.disabled_methods) >= len(DepositRequest.METHOD_CHOICES) - len(DepositRequest.RETIRED)

    @property
    def qr_urls(self):
        return {k: '/media/' + n for k, n in (self.qr_codes or {}).items() if n}

    def deposit_method_enabled(self, key):
        return key not in DepositRequest.RETIRED and key not in self.disabled_methods

    def __str__(self):
        return f"{self.site_name} Settings"

    def get_mailtrap_api_token(self):
        from django.conf import settings
        return (self.mailtrap_api_token or getattr(settings, 'MAILTRAP_API_TOKEN', '')).strip()

    def get_sender_email(self):
        from django.conf import settings
        if self.sender_email:
            return self.sender_email.strip()
        env_from = getattr(settings, 'DEFAULT_FROM_EMAIL', '')
        if env_from:
            return env_from.strip()
        domain = self.domain or 'elvarionholdings.com'
        name = self.site_name or 'Elvarion Holdings'
        return f"{name} <support@{domain}>"

    def is_email_configured(self):
        from django.conf import settings
        return bool(self.get_mailtrap_api_token() or self.smtp_host or getattr(settings, 'EMAIL_HOST', ''))

    @classmethod
    def get_settings(cls):
        obj, _ = cls.objects.get_or_create(id=1)
        return obj


class KYCSubmission(models.Model):
    ID_TYPE_CHOICES = (
        ('passport', 'International Passport'),
        ('national_id', 'National Identity Card'),
        ('drivers_license', "Driver's License"),
    )
    STATUS_CHOICES = (
        ('pending', 'Pending Compliance Review'),
        ('approved', 'Verified Tier-1 Approved'),
        ('rejected', 'Declined / Action Required'),
    )
    SOURCE_OF_WEALTH_CHOICES = (
        ('employment', 'Executive Employment & Salary'),
        ('business', 'Corporate Dividends & Business Profits'),
        ('investments', 'Investment Portfolio & Capital Gains'),
        ('inheritance', 'Family Trust & Inheritance'),
        ('crypto', 'Cryptocurrency Capital Gains'),
    )

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='kyc_submissions')
    submission_id = models.CharField(max_length=64, unique=True, default=uuid.uuid4)
    full_legal_name = models.CharField(max_length=200)
    date_of_birth = models.DateField(null=True, blank=True)
    residential_address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=30)
    country = models.CharField(max_length=100, default='United States')
    
    id_type = models.CharField(max_length=30, choices=ID_TYPE_CHOICES, default='passport')
    id_number = models.CharField(max_length=100)
    id_front_image = models.ImageField(upload_to='kyc_documents/', blank=True, null=True)
    id_back_image = models.ImageField(upload_to='kyc_documents/', blank=True, null=True)
    proof_of_address = models.ImageField(upload_to='kyc_documents/', blank=True, null=True)
    selfie_image = models.ImageField(upload_to='kyc_documents/', blank=True, null=True)
    
    source_of_wealth = models.CharField(max_length=50, choices=SOURCE_OF_WEALTH_CHOICES, default='employment')
    estimated_net_worth = models.CharField(max_length=100, default='$1,000,000 - $5,000,000')
    pep_status = models.BooleanField(default=False, help_text='Politically Exposed Person Declaration')
    
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    admin_notes = models.TextField(blank=True, default='')
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-submitted_at']

    def __str__(self):
        return f"KYC: {self.full_legal_name} ({self.user.username}) [{self.status}]"



# ---------------- TRADING (crypto, metals, stocks) ----------------

class TradingAsset(models.Model):
    CATEGORY_CHOICES = (
        ('crypto', 'Crypto'),
        ('metal', 'Gold & Metals'),
        ('stock', 'Stocks'),
        ('forex', 'Forex'),
    )
    symbol = models.CharField(max_length=12, unique=True)
    name = models.CharField(max_length=80)
    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES, default='crypto')
    base_price = models.DecimalField(max_digits=18, decimal_places=4, help_text='Reference price in USD. The live feed moves around this value.')
    volatility = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('1.00'), help_text='1.00 = normal movement, 2.00 = twice as lively')
    decimals = models.PositiveSmallIntegerField(default=2, help_text='Decimals shown for quantity')
    icon = models.CharField(max_length=40, default='coins', help_text='Font Awesome icon name')
    order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['order', 'symbol']

    def __str__(self):
        return f"{self.symbol} - {self.name}"


class Holding(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='holdings')
    asset = models.ForeignKey(TradingAsset, on_delete=models.CASCADE, related_name='holdings')
    quantity = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal('0'))
    avg_price = models.DecimalField(max_digits=18, decimal_places=4, default=Decimal('0'))
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('user', 'asset')

    def __str__(self):
        return f"{self.user.username}: {self.quantity} {self.asset.symbol}"


class Trade(models.Model):
    SIDE_CHOICES = (('buy', 'Buy'), ('sell', 'Sell'))
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='trades')
    asset = models.ForeignKey(TradingAsset, on_delete=models.PROTECT, related_name='trades')
    side = models.CharField(max_length=4, choices=SIDE_CHOICES)
    quantity = models.DecimalField(max_digits=24, decimal_places=8)
    price = models.DecimalField(max_digits=18, decimal_places=4)
    total = models.DecimalField(max_digits=18, decimal_places=2)
    realized_pl = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal('0.00'))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user.username} {self.side} {self.quantity} {self.asset.symbol} @ {self.price}"


class EmailOTP(models.Model):
    PURPOSES = (('verify', 'Email verification'), ('reset', 'Password reset'), ('login', 'Sign-in'))
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='otp_codes')
    purpose = models.CharField(max_length=10, choices=PURPOSES)
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user.username} {self.purpose} {self.created_at:%Y-%m-%d %H:%M}"


class OptionTrade(models.Model):
    """Quick Trade: call the next price move (up / down) over a short timer."""
    DIRECTION_CHOICES = (('up', 'Up'), ('down', 'Down'))
    STATUS_CHOICES = (('open', 'Open'), ('won', 'Won'), ('lost', 'Lost'), ('draw', 'Refunded'))
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='option_trades')
    asset = models.ForeignKey(TradingAsset, on_delete=models.PROTECT, related_name='option_trades')
    direction = models.CharField(max_length=4, choices=DIRECTION_CHOICES)
    stake = models.DecimalField(max_digits=14, decimal_places=2)
    payout_pct = models.PositiveSmallIntegerField(default=80)
    entry_price = models.DecimalField(max_digits=18, decimal_places=6)
    exit_price = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    duration = models.PositiveIntegerField(help_text='seconds')
    opened_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=6, choices=STATUS_CHOICES, default='open')
    result_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'), help_text='Profit (+) or loss (-)')

    class Meta:
        ordering = ['-opened_at']

    def __str__(self):
        return f"{self.user.username} {self.direction} {self.asset.symbol} ${self.stake} ({self.status})"


class StoredFile(models.Model):
    """Uploaded file kept in the database (see core/storage.py)."""
    name = models.CharField(max_length=255, unique=True)
    content_type = models.CharField(max_length=100, default='application/octet-stream')
    data = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name
