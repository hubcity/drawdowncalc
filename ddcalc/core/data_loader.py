import re
import os
import logging

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

# Required Minimal Distributions from IRA starting with age 73 (or 75 per SECURE 2.0)
# IRS Uniform Lifetime Table (unchanged for 2027)
RMD = [27.4, 26.5, 25.5, 24.6, 23.7, 22.9, 22.0, 21.1, 20.2, 19.4,  # age 72-81
       18.5, 17.7, 16.8, 16.0, 15.2, 14.4, 13.7, 12.9, 12.2, 11.5,  # age 82-91
       10.8, 10.1,  9.5,  8.9,  8.4,  7.8,  7.3,  6.8,  6.4,  6.0,  # age 92-101
        5.6,  5.2,  4.9,  4.6,  4.3,  4.1,  3.9,  3.7,  3.5,  3.4,  # age 102+
        3.3,  3.1,  3.0,  2.9,  2.8,  2.7,  2.5,  2.3,  2.0,  2.0]

def agelist(str_val):
    for x in str_val.split(','):
        m = re.match(r'^(\d+)(-(\d+)?)?$', x)
        if m:
            s = int(m.group(1))
            e = s
            if m.group(2):
                e = m.group(3)
                if e:
                    e = int(e)
                else:
                    e = 120
            for a in range(s,e+1):
                yield a
        else:
            raise Exception("Bad age " + str_val)

class Data:
    def load_config(self, config_source):
        """
        Loads configuration data either from a file path or a dictionary.

        Args:
            config_source: Either a string representing the file path
                           or a dictionary containing the configuration.
        """
        if isinstance(config_source, str):
            logging.info(f"Loading configuration from file: {config_source}")
            with open(config_source, 'rb') as conffile: # Use 'rb' for tomllib
                d = tomllib.load(conffile)
        elif isinstance(config_source, dict):
            logging.info("Loading configuration from dictionary.")
            d = config_source
        else:
            raise TypeError("config_source must be a file path (str) or a dictionary (dict)")

        self.i_rate = 1 + d.get('inflation', 0) / 100       # inflation rate: 2.5 -> 1.025
        self.r_rate = 1 + d.get('returns', 6) / 100         # invest rate: 6 -> 1.06

        self.startage = d['startage']
        self.halfage = self.startage
        self.birthmonth = d.get('birthmonth', 1)
        if (self.birthmonth >= 7):
            self.halfage = self.startage - 1.0
        self.endage = d.get('endage', max(96, self.startage+5)) + 1

        # 2027 federal tax table fallbacks (MFJ; loaded from reference/taxes_federal.toml when available)
        default_taxrates = [[0,      10],
                            [25600,  12],
                            [104050, 22],
                            [218250, 24],
                            [416650, 32],
                            [529100, 35],
                            [793650, 37]]
        default_stded = 33200
        default_stded_extra65 = 3400
        default_state_taxrates = [[0, 0]]
        default_cg_taxrates = [[0,        0],
                               [102100,  15],
                               [633600,  20]]

        self.tax_year = 2027

        tmp_taxrates = default_taxrates
        tmp_state_taxrates = default_state_taxrates
        tmp_cg_taxrates = default_cg_taxrates
        self.status = 'MFJ'
        self.state_status = None
        self.stded = default_stded
        self.stded_extra65 = default_stded_extra65
        self.senior_bonus_deduction = 12000
        self.senior_bonus_phaseout_start = 150000
        self.senior_bonus_phaseout_rate = 0.12
        self.senior_bonus_start_year = 2025
        self.senior_bonus_end_year = 2028
        self.state_stded = default_stded
        self.state_taxes_ss = True
        self.state_taxes_retirement_income = True
        self.nii = 250000
        self.fpl_amount = 0 # Initialize FPL amount

        state_abbr = None
        if 'taxes' in d:
            tmp_taxrates = d['taxes'].get('taxrates', default_taxrates)
            tmp_state_taxrates = d['taxes'].get('state_rate', default_state_taxrates)
            tmp_cg_taxrates = d['taxes'].get('cg_taxrates', default_cg_taxrates)
            if (type(tmp_state_taxrates) is not list):
                tmp_state_taxrates = [[0, tmp_state_taxrates]]
            self.stded = d['taxes'].get('stded', default_stded)
            self.state_stded = d['taxes'].get('state_stded', self.stded)
            self.nii = d['taxes'].get('nii', 250000)
            state_abbr = d['taxes'].get('state', None)

        # --- Load Federal Tax Data (Moved outside 'if taxes in d' to always load FPL if ACA info present) ---
        # This ensures FPL is loaded even if the [taxes] section is minimal or absent,
        # as long as ACA info is provided.
        federal_tax_file_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'reference', 'taxes_federal.toml')
        all_federal_data = None # Initialize to ensure it's defined
        try:
            filing_status = d['taxes'].get('filing_status', 'MFJ') # Default to MFJ if not specified
            logging.debug(f"Attempting to load federal tax data from: {federal_tax_file_path}")
            federal_section_key = f"Federal_{filing_status}"

            try:
                with open(federal_tax_file_path, 'rb') as f:
                    all_federal_data = tomllib.load(f)
                self.tax_year = all_federal_data.get('tax_year', self.tax_year)
                federal_data = all_federal_data.get(federal_section_key)
                if federal_data:
                    logging.debug(f"Found federal tax data for filing status: {filing_status}")
                    self.status = filing_status
                    tmp_taxrates = federal_data.get('brackets', tmp_taxrates)
                    self.stded = federal_data.get('standard_deduction', self.stded)
                    self.stded_extra65 = federal_data.get('standard_deduction_extra65', self.stded_extra65)
                    self.senior_bonus_deduction = federal_data.get('senior_bonus_deduction', 0)
                    self.senior_bonus_phaseout_start = federal_data.get('senior_bonus_phaseout_start', 0)
                    self.senior_bonus_phaseout_rate = federal_data.get('senior_bonus_phaseout_rate', 0.0)
                    self.senior_bonus_start_year = federal_data.get('senior_bonus_start_year', 2025)
                    self.senior_bonus_end_year = federal_data.get('senior_bonus_end_year', 2028)
                    self.nii = federal_data.get('net_investment_income_threshold', self.nii)
                    tmp_cg_taxrates = federal_data.get('capital_gains_taxrates', tmp_cg_taxrates)
                else:
                    logging.info(f"Warning: Federal tax section '{federal_section_key}' not found in {federal_tax_file_path}. Using default MFJ values.")
            except FileNotFoundError:
                logging.warning(f"Warning: Federal tax file not found at {federal_tax_file_path}. Using default MFJ values.")
            except Exception as e:
                logging.warning(f"Error loading federal tax data: {e}. Using default MFJ values.")
        except Exception as e: # Catch errors if 'taxes' or 'filing_status' is missing
            logging.warning(f"Could not determine filing status for federal tax load: {e}. Using default MFJ values for rates/stded/nii.")
            # Ensure all_federal_data is loaded if only filing_status was the issue, for FPL.
            if not all_federal_data and os.path.exists(federal_tax_file_path):
                 with open(federal_tax_file_path, 'rb') as f:
                    all_federal_data = tomllib.load(f)
                 self.tax_year = all_federal_data.get('tax_year', self.tax_year)

        # --- State Tax Loading Logic ---
        if state_abbr: # state_abbr is defined if 'taxes' and 'state' are in config
            state_abbr = state_abbr.upper()
            filing_status_for_state = d.get('taxes', {}).get('filing_status', 'MFJ') # Get filing_status again for state context
            state_tax_file_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'reference', 'taxes_state.toml')
            logging.debug(f"Attempting to load state tax data from: {state_tax_file_path}")
            try:
                with open(state_tax_file_path, 'rb') as f: # Use 'rb' for tomllib
                    all_state_data_toml = tomllib.load(f) # Renamed to avoid conflict
                heading = f'{state_abbr}_{filing_status_for_state}'
                state_data = all_state_data_toml.get(heading)
                if state_data:
                    logging.debug(f"Found tax data for state: {heading}")
                    self.state_status = heading
                    tmp_state_taxrates = state_data.get('brackets', default_state_taxrates)
                    self.state_stded = state_data.get('standard_deduction', 0)
                    self.state_taxes_ss = state_data.get('tax_social_security', True)
                    self.state_taxes_retirement_income = state_data.get('tax_retirement_income', True)
                else:
                    logging.warning(f"Warning: State abbreviation '{heading}' not found in {state_tax_file_path}. Defaulting to no state tax.")
                    tmp_state_taxrates = default_state_taxrates
                    self.state_stded = 0
            except FileNotFoundError:
                logging.warning(f"Warning: State tax file not found at {state_tax_file_path}. Defaulting to no state tax.")
                tmp_state_taxrates = default_state_taxrates
                self.state_stded = 0

        # --- FPL Lookup ---
        self.aca = d.get('aca', {'premium': 0, 'slcsp': 0, 'covered': 1})
        aca_covered_people = self.aca.get('covered', self.aca.get('people', 1))
        # Use state_abbr from taxes section if available, otherwise default or handle error
        fpl_state_key_suffix = ""
        if state_abbr == "AK":
            fpl_state_key_suffix = "_AK"
        elif state_abbr == "HI":
            fpl_state_key_suffix = "_HI"

        fpl_section_key = f"FPL{fpl_state_key_suffix}"
        
        if all_federal_data and fpl_section_key in all_federal_data:
            fpl_table = dict(all_federal_data[fpl_section_key].get('fpl', []))
            self.fpl_amount = fpl_table.get(aca_covered_people, fpl_table.get(min(fpl_table.keys(), key=lambda k: abs(k-aca_covered_people)), 0)) # Get for covered, or closest, or 0
            logging.debug(f"FPL for {aca_covered_people} people in {state_abbr or 'N/A'} ({fpl_section_key}): {self.fpl_amount}")
        else:
            logging.warning(f"Warning: FPL section '{fpl_section_key}' not found in federal tax data or federal data not loaded. FPL set to 0.")
            self.fpl_amount = 0

        # --- ACA Reference Data ---
        aca_ref = all_federal_data.get('ACA', {}) if all_federal_data else {}
        self.aca_fpl_cliff = aca_ref.get('fpl_cliff_multiplier', 4.0)
        self.aca_brackets = aca_ref.get('brackets', [
            [0.0678, "200"],
            [0.0772, "225"],
            [0.0866, "250"],
            [0.0944, "275"],
            [0.1022, "400"]
        ])

        # --- Medicare & IRMAA Lookup ---
        medicare_ref = all_federal_data.get('Medicare', {}) if all_federal_data else {}
        default_part_b = medicare_ref.get('part_b_base', 209.40)
        default_part_d = medicare_ref.get('part_d_base', 0.0)

        irmaa_section_key = f"IRMAA_{self.status}"
        irmaa_data = all_federal_data.get(irmaa_section_key, all_federal_data.get('IRMAA_MFJ', {})) if all_federal_data else {}
        self.irmaa_brackets = irmaa_data.get('brackets', [
            [112000 if self.status == 'Single' else 224000, 83.70, 15.40],
            [141000 if self.status == 'Single' else 282000, 209.40, 39.70],
            [177000 if self.status == 'Single' else 354000, 335.00, 64.00],
            [212000 if self.status == 'Single' else 424000, 460.60, 88.30],
            [500000 if self.status == 'Single' else 750000, 502.40, 96.40]
        ])

        default_medicare_covered = 2 if self.status == 'MFJ' else 1
        user_medicare = d.get('medicare', {})
        self.medicare = {
            'enabled': user_medicare.get('enabled', True),
            'part_b_base': user_medicare.get('part_b_base', default_part_b),
            'part_d_base': user_medicare.get('part_d_base', default_part_d),
            'supplemental': user_medicare.get('supplemental', 0.0),
            'covered': user_medicare.get('covered', user_medicare.get('people', default_medicare_covered)),
            'enable_irmaa': user_medicare.get('enable_irmaa', True),
            'irmaa_lookback': user_medicare.get('irmaa_lookback', True),
        }

        self.taxrates = [[x,y/100.0] for (x,y) in tmp_taxrates]
        cutoffs = [x[0] for x in self.taxrates][1:] + [1e8]
        self.taxtable = list(map(lambda x, y: [x[1], x[0], y], self.taxrates, cutoffs))
        self.state_taxrates = [[x,y/100.0] for (x,y) in tmp_state_taxrates]
        cutoffs = [x[0] for x in self.state_taxrates][1:] + [1e8]
        self.state_taxtable = list(map(lambda x, y: [x[1], x[0], y], self.state_taxrates, cutoffs))
        self.has_state_tax = any(rate > 0 for rate, low, high in self.state_taxtable)
        if not self.has_state_tax:
            self.state_stded = 0
            self.state_taxes_ss = False
            self.state_taxes_retirement_income = False
        self.cg_taxrates = [[x,y/100.0] for (x,y) in tmp_cg_taxrates]
        cutoffs = [x[0] for x in self.cg_taxrates][1:] + [1e8]
        self.cg_taxtable = list(map(lambda x, y: [x[1], x[0], y], self.cg_taxrates, cutoffs))

        # vper calculations not needed for PuLP variable setup
        self.retireage = self.startage
        self.numyr = self.endage - self.retireage

        self.aftertax = d.get('aftertax', {'bal': 0})
        if 'basis' not in self.aftertax:
            self.aftertax['basis'] = 0
        if 'distributions' not in self.aftertax:
            self.aftertax['distributions'] = 0.0
        self.aftertax['distributions'] *= 0.01

        self.IRA = d.get('IRA', {'bal': 0})

        self.roth = d.get('roth', {'bal': 0})
        if 'contributions' not in self.roth:
            self.roth['contributions'] = []

        logging.debug(self.taxtable)
        logging.debug(self.state_taxtable)

        self.parse_expenses(d)

    def parse_expenses(self, S):
        """ Return array of income/expense per year """
        INC = [0] * self.numyr
        INC_SS = [0] * self.numyr
        EXP = [0] * self.numyr
        TAX = [0] * self.numyr
        TAX_SS = [0] * self.numyr
        STATE_TAX = [0] * self.numyr
        STATE_TAX_SS = [0] * self.numyr
        CEILING = [50_000_000] * self.numyr

        for k,v in S.get('expense', {}).items():
            for age in agelist(v['age']):
                year_idx = age - self.retireage
                if 0 <= year_idx < self.numyr:
                    amount = v['amount']
                    if v.get('inflation'):
                        # Inflation applies from start age
                        amount *= self.i_rate ** (age - self.startage)
                    EXP[year_idx] += amount

        for k,v in S.get('income', {}).items():
            firstyear = True
            for age in agelist(v['age']):
                year_idx = age - self.retireage
                if 0 <= year_idx < self.numyr:
                    ceil = v.get('ceiling', 50_000_000)
                    if v.get('inflation'):
                        # Inflation applies from start age
                         ceil *= self.i_rate ** (age - self.startage)
                    CEILING[year_idx] = min(CEILING[year_idx], ceil)

                    amount = v['amount']
                    if v.get('inflation') or (k == 'social_security'):
                        # Inflation applies from start age
                        amount *= self.i_rate ** (age - self.startage)

                    is_taxable = v.get('tax', (k == 'social_security'))
                    is_state_taxable = v.get('state_tax', is_taxable) # Defaults to federal taxability

                    if k == 'social_security':
                        # Social Security taxability
                        prorated_amount = amount if not firstyear else (13 - self.birthmonth) / 12 * amount
                        INC_SS[year_idx] += prorated_amount
                        TAX_SS[year_idx] += prorated_amount * 0.85
                        if self.has_state_tax and self.state_taxes_ss:
                            STATE_TAX_SS[year_idx] += prorated_amount * 0.85
                    else:
                        # Other income taxability
                        INC[year_idx] += amount
                        if is_taxable:
                            TAX[year_idx] += amount
                        if self.has_state_tax and is_state_taxable:
                            STATE_TAX[year_idx] += amount
                firstyear = False
        self.income = INC
        self.expenses = EXP
        self.taxed_income = TAX
        self.state_taxed_income = STATE_TAX
        self.social_security = INC_SS
        self.social_security_taxed = TAX_SS
        self.state_social_security_taxed = STATE_TAX_SS
        self.income_ceiling = CEILING
