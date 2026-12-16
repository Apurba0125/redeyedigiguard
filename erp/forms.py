from django import forms
from django.contrib.auth import password_validation

from website import catalog
from website.models import Employee

from .models import CAPABILITIES, Role, StaffMember, normalize_mobile
from .services import is_default_password


class LoginForm(forms.Form):
    mobile = forms.CharField(label="Mobile number", max_length=20,
                             widget=forms.TextInput(attrs={"autocomplete": "username", "inputmode": "tel",
                                                           "placeholder": "10-digit mobile number"}))
    password = forms.CharField(label="Password", max_length=128,
                               widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class NewPasswordForm(forms.Form):
    password1 = forms.CharField(label="New password", max_length=128,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="Type it again", max_length=128,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2:
            if p1 != p2:
                self.add_error("password2", "The two passwords do not match.")
            elif is_default_password(p1):
                self.add_error("password1", "Choose a password of your own, not the default first password.")
            elif self.user.check_password(p1):
                self.add_error("password1", "Choose a password different from your current one.")
            else:
                try:
                    password_validation.validate_password(p1, self.user)
                except forms.ValidationError as e:
                    self.add_error("password1", e)
        return data


class VisitForm(forms.Form):
    owner_name = forms.CharField(label="Owner name", max_length=100, min_length=2)
    property_type = forms.ChoiceField(label="Shop / property type",
                                      choices=[("", "Choose…")] + [(p, p) for p in catalog.PROPERTY_TYPES])
    remarks = forms.CharField(label="Remarks", max_length=1000, min_length=3,
                              widget=forms.Textarea(attrs={"rows": 3}))
    latitude = forms.DecimalField(max_digits=9, decimal_places=6, min_value=-90, max_value=90,
                                  widget=forms.HiddenInput,
                                  error_messages={"required": "Location not found yet. Allow location access and wait for it."})
    longitude = forms.DecimalField(max_digits=9, decimal_places=6, min_value=-180, max_value=180,
                                   widget=forms.HiddenInput,
                                   error_messages={"required": "Location not found yet. Allow location access and wait for it."})
    accuracy = forms.IntegerField(required=False, min_value=0, widget=forms.HiddenInput)
    address = forms.CharField(required=False, max_length=300, widget=forms.HiddenInput)
    token = forms.UUIDField(widget=forms.HiddenInput)

    def clean(self):
        data = super().clean()
        lat, lon = data.get("latitude"), data.get("longitude")
        if lat is not None and lon is not None and abs(lat) < 0.0001 and abs(lon) < 0.0001:
            raise forms.ValidationError("The location could not be read. Please refresh the location.")
        if data.get("accuracy") is not None:
            data["accuracy"] = min(data["accuracy"], 2_000_000)
        return data


class StaffForm(forms.ModelForm):
    # accept "+91 98300 12345" etc.; cleaned to 10 digits below
    mobile = forms.CharField(label="Mobile number (used to log in)", max_length=20)

    class Meta:
        model = StaffMember
        fields = ["full_name", "mobile", "email", "role", "employee"]
        labels = {"mobile": "Mobile number (used to log in)"}

    def __init__(self, *args, roles=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].queryset = roles if roles is not None else Role.objects.none()
        self.fields["employee"].queryset = Employee.objects.filter(is_active=True)
        self.fields["employee"].required = False
        self.fields["mobile"].widget.attrs.update({"inputmode": "tel", "placeholder": "10-digit mobile number"})
        if self.instance.pk:
            # the role is part of the employee code; changing it later would not change the code
            self.fields["role"].help_text = "Changing the role changes what this person can do; the code stays."

    def clean_mobile(self):
        mobile = normalize_mobile(self.cleaned_data.get("mobile"))
        if not mobile:
            raise forms.ValidationError("Enter a valid 10-digit Indian mobile number.")
        if StaffMember.objects.filter(mobile=mobile).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Another staff login already uses this mobile number.")
        return mobile


class StationCheckboxes(forms.CheckboxSelectMultiple):
    """Police station tick boxes that carry their district ids, so the page can show only the chosen districts'."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.district_ids = {}

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        pk = getattr(value, "value", value)
        option["attrs"]["data-districts"] = " ".join(str(d) for d in self.district_ids.get(pk, []))
        return option


AREA_REQUIRED = "Add at least one area this vendor serves: a police station, town, locality or PIN code."


VENDOR_EMAIL_HELP = ("Proposals with the bill PDF, work orders and payment advice are emailed here. "
                     "Required for vendors who supply material or do installation.")
VENDOR_DOC_ACCEPT = "application/pdf,image/jpeg,image/png,.pdf,.jpg,.jpeg,.png"


class VendorForm(forms.ModelForm):
    mobile = forms.CharField(label="Mobile number", max_length=20)
    email = forms.EmailField(label="Email ID", max_length=254, required=False, help_text=VENDOR_EMAIL_HELP,
                             widget=forms.EmailInput(attrs={"placeholder": "e.g. orders@vendorfirm.com",
                                                            "autocomplete": "email", "inputmode": "email"}))

    class Meta:
        from .models import Vendor
        model = Vendor
        fields = ["name", "contact_person", "mobile", "email", "address", "home_district", "home_town", "home_pin",
                  "pan_number", "pan_document",
                  "gst_number", "gst_document", "supplies_material", "does_installation",
                  "supplies_manpower", "supplies_speaker_kit", "supplies_other", "other_supplies", "districts", "police_stations", "towns",
                  "localities", "pin_codes", "notes", "is_active"]
        widgets = {
            "home_town": forms.TextInput(attrs={"placeholder": "e.g. Barasat"}),
            "home_pin": forms.TextInput(attrs={"placeholder": "e.g. 700124", "inputmode": "numeric", "autocomplete": "off"}),
            "pan_number": forms.TextInput(attrs={"placeholder": "ABCDE1234F", "autocapitalize": "characters",
                                                 "style": "text-transform:uppercase", "maxlength": 12,
                                                 "autocomplete": "off"}),
            "gst_number": forms.TextInput(attrs={"placeholder": "19ABCDE1234F1ZX", "autocapitalize": "characters",
                                                 "style": "text-transform:uppercase", "maxlength": 17,
                                                 "autocomplete": "off"}),
            "pan_document": forms.FileInput(attrs={"accept": VENDOR_DOC_ACCEPT}),
            "gst_document": forms.FileInput(attrs={"accept": VENDOR_DOC_ACCEPT}),
            "other_supplies": forms.TextInput(attrs={"placeholder": "e.g. Electrical work, networking"}),
            "districts": forms.CheckboxSelectMultiple, "police_stations": StationCheckboxes,
            "notes": forms.Textarea(attrs={"rows": 3}),
            "towns": forms.TextInput(attrs={"data-tags": "town", "placeholder": "Type a town, press Enter"}),
            "localities": forms.TextInput(attrs={"data-tags": "locality",
                                                 "placeholder": "Type a para / ward / market, press Enter"}),
            "pin_codes": forms.TextInput(attrs={"data-tags": "pin", "inputmode": "numeric",
                                                "placeholder": "Type a 6-digit PIN, press Enter"}),
        }

    def __init__(self, *args, **kwargs):
        from website.models import District, PoliceStation

        super().__init__(*args, **kwargs)
        for name in ("pan_number", "gst_number", "pan_document", "gst_document"):
            if name in self.fields:
                self.fields[name].required = True  # every vendor (an uploaded file stays when editing)
        self.fields["districts"].queryset = District.objects.filter(is_active=True).order_by("name")
        if "home_district" in self.fields:
            self.fields["home_district"].queryset = District.objects.filter(is_active=True).order_by("name")
            self.fields["home_district"].empty_label = "Choose the district"
            pin = self.fields["home_pin"]  # "700 124" with a space is fine too
            self.fields["home_pin"] = forms.CharField(label=pin.label, required=False, max_length=12, widget=pin.widget)
        if "police_stations" in self.fields:
            ps_field = self.fields["police_stations"]
            ps_field.queryset = PoliceStation.objects.filter(is_active=True).order_by("name")
            ps_field.label_from_instance = lambda ps: ps.name
            widget = ps_field.widget
            if isinstance(widget, StationCheckboxes):
                ids = {}
                for ps_id, d_id in PoliceStation.districts.through.objects.values_list("policestation_id",
                                                                                       "district_id"):
                    ids.setdefault(ps_id, []).append(d_id)
                widget.district_ids = ids

    def _list(self, name, limit):
        from .models import Vendor

        items = Vendor.split_list(self.cleaned_data.get(name))
        text = ", ".join(items)
        if len(text) > limit:
            raise forms.ValidationError("Too many — keep the list under %d characters." % limit)
        return items, text

    def clean_towns(self):
        return self._list("towns", 400)[1]

    def clean_localities(self):
        return self._list("localities", 500)[1]

    def clean_home_pin(self):
        from website.validators import valid_wb_pin

        pin = "".join((self.cleaned_data.get("home_pin") or "").split())
        if pin and not valid_wb_pin(pin):
            raise forms.ValidationError("Enter a valid 6-digit West Bengal PIN code.")
        return pin

    def clean_pin_codes(self):
        from website.validators import valid_wb_pin

        items, text = self._list("pin_codes", 300)
        bad = [p for p in items if not valid_wb_pin(p)]
        if bad:
            raise forms.ValidationError("Not a valid 6-digit West Bengal PIN code: %s." % ", ".join(bad))
        return text

    def _doc(self, name):
        from website.validators import check_upload

        f = self.cleaned_data.get(name)
        if f and hasattr(f, "content_type"):  # a new upload (not the file already saved)
            error = check_upload(f, allow_pdf=True, allow_images=True)
            if error:
                raise forms.ValidationError(error)
        return f

    def clean_pan_document(self):
        return self._doc("pan_document")

    def clean_gst_document(self):
        return self._doc("gst_document")

    def clean(self):
        data = super().clean()
        keys = ("police_stations", "towns", "localities", "pin_codes")
        if not any(data.get(k) for k in keys) and not any(k in self._errors for k in keys):
            self.add_error(None, forms.ValidationError(AREA_REQUIRED, code="no_area"))
        if (data.get("supplies_material") or data.get("does_installation")) and not data.get("email") \
                and "email" not in self._errors:
            self.add_error("email", "Enter the vendor's email — proposals, work orders and payment advice are sent "
                                    "to it.")
        stations, districts = data.get("police_stations"), data.get("districts")
        if stations and districts:
            chosen = {d.pk for d in districts}
            outside = [ps.name for ps in stations if not chosen & {d.pk for d in ps.districts.all()}]
            if outside:
                self.add_error("police_stations", "Not in the districts ticked above: %s. Tick its district too."
                               % ", ".join(outside))
        return data

    def clean_mobile(self):
        mobile = normalize_mobile(self.cleaned_data.get("mobile"))
        if not mobile:
            raise forms.ValidationError("Enter a valid 10-digit Indian mobile number.")
        return mobile

    def clean_email(self):
        return (self.cleaned_data.get("email") or "").strip().lower()


class RoleForm(forms.ModelForm):
    capabilities = forms.MultipleChoiceField(choices=CAPABILITIES, required=False,
                                             widget=forms.CheckboxSelectMultiple, label="What this role can do")

    class Meta:
        model = Role
        fields = ["name", "code", "description", "capabilities", "hr_can_assign", "is_active", "order"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["code"].disabled = True
            self.initial["capabilities"] = list(self.instance.capabilities or [])
