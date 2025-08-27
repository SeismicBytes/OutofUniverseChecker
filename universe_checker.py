import streamlit as st
import pandas as pd
import io

# --- Helper Functions ---

def read_file(file):
    """Function to read a file (supports both CSV and Excel)"""
    try:
        if file.name.endswith('.csv'):
            return pd.read_csv(file)
        elif file.name.endswith('.xlsx'):
            return pd.read_excel(io.BytesIO(file.getvalue()))
        else:
            raise ValueError("Unsupported file format.")
    except Exception as e:
        raise ValueError(f"Error reading file '{file.name}': {str(e)}")

def read_universe_file(file):
    """
    Reads the new, tidy universe file and prepares it for analysis.
    It automatically "melts" the revenue columns and cleans the quota data.
    """
    try:
        df = read_file(file)
    except Exception as e:
        raise ValueError(f"Could not read Universe file. Error: {e}")

    id_vars = [col for col in df.columns if 'US $' not in col]
    value_vars = [col for col in df.columns if 'US $' in col]

    if not value_vars: raise ValueError("Could not find any revenue columns (containing 'US $') in the Universe file.")
    if 'Country' not in id_vars or 'Sector Groups' not in id_vars: raise ValueError("Universe file must contain 'Country' and 'Sector Groups' columns.")

    universe_tidy = pd.melt(df, id_vars=id_vars, value_vars=value_vars, var_name='Revenue', value_name='Quota')
    
    # --- THIS IS THE FIX ---
    # Convert 'Quota' column to a numeric type. 'coerce' will turn any non-numeric
    # values (like spaces ' ') into NaN (Not a Number).
    universe_tidy['Quota'] = pd.to_numeric(universe_tidy['Quota'], errors='coerce')
    
    # Now, we can safely drop all rows where Quota is NaN (which includes the bad data).
    universe_tidy = universe_tidy.dropna(subset=['Quota'])
    
    # Finally, convert the clean column to integers.
    universe_tidy['Quota'] = universe_tidy['Quota'].astype(int)
    
    # Rename and select final columns
    universe_tidy = universe_tidy.rename(columns={'Sector Groups': 'Industry'})
    universe_tidy = universe_tidy[['Country', 'Industry', 'Revenue', 'Quota']]

    return universe_tidy

def preprocess_data_file(df):
    """
    Cleans the raw data file by renaming columns for consistency.
    """
    rename_map = {'Respid': 'responseid', 'D1': 'Country', 'D6': 'Revenue', 'D7': 'Industry (Name)', 'HidD7_2': 'Industry (Code)'}
    final_rename = {raw_name: standard_name for raw_name, standard_name in rename_map.items() if raw_name in df.columns}
    df = df.rename(columns=final_rename)
    
    required_cols = ['responseid', 'Country', 'Revenue']
    if not all(col in df.columns for col in required_cols):
        missing = [col for col in required_cols if col not in df.columns]
        raise ValueError(f"Data file is missing required columns after renaming: {', '.join(missing)}.")
        
    if 'Industry (Name)' not in df.columns and 'Industry (Code)' not in df.columns:
        raise ValueError("Data file must contain an industry column, like 'D7' or 'HidD7_2'.")

    return df

def process_files(data_df, universe_df, industry_col_to_match):
    """
    Processes the data and universe files to find excess respondents and quota fulfillment stats.
    """
    if industry_col_to_match not in data_df.columns:
        raise ValueError(f"The selected industry column '{industry_col_to_match}' does not exist in the data file.")

    grouping_cols = ['Country', industry_col_to_match, 'Revenue']
    grouped_data = data_df.groupby(grouping_cols).agg(Count=('responseid', 'size'), response_ids=('responseid', list)).reset_index()

    merged_df = pd.merge(grouped_data, universe_df.rename(columns={'Industry': industry_col_to_match}), on=grouping_cols, how='left')
    merged_in_universe = merged_df.dropna(subset=['Quota']).copy()
    
    merged_in_universe['Quota'] = merged_in_universe['Quota'].astype(int)
    merged_in_universe['excess'] = (merged_in_universe['Count'] - merged_in_universe['Quota']).clip(lower=0)
    merged_in_universe['Fulfillment Percentage (%)'] = ((merged_in_universe['Count'] / merged_in_universe['Quota']) * 100).clip(upper=100).round(2)

    excess_respondents = []
    for _, row in merged_in_universe[merged_in_universe['excess'] > 0].iterrows():
        excess_ids = sorted(row['response_ids'])[-int(row['excess']):]
        for resp_id in excess_ids:
            excess_respondents.append({
                'Country': row['Country'], 'Industry': row[industry_col_to_match], 'Revenue': row['Revenue'],
                'Quota': int(row['Quota']), 'Count': row['Count'], 'Excess Count': int(row['excess']), 'Response ID': resp_id
            })
    excess_df = pd.DataFrame(excess_respondents)
    
    fulfillment_df = merged_in_universe.rename(columns={industry_col_to_match: 'Industry'})
    fulfillment_df = fulfillment_df[['Country', 'Industry', 'Revenue', 'Count', 'Quota', 'Fulfillment Percentage (%)']]
    fulfillment_df = fulfillment_df.sort_values(by='Fulfillment Percentage (%)', ascending=False)
    
    return excess_df, fulfillment_df

def main():
    st.title("Out of Universe Checker")
    st.header("File Format Instructions")
    st.markdown("""
    ### Universe File (CSV or Excel)
    A simple table with columns: `Country`, `Sector Groups`, and multiple revenue columns (e.g., "US $500million...").
    ### Data File (CSV or Excel)
    Contains respondent data with columns like `Respid`, `D1` (Country), `D6` (Revenue), and `D7` or `HidD7_2` (Industry).
    """)

    st.header("Upload Files")
    universe_file = st.file_uploader("Upload Universe File", type=['csv', 'xlsx'])
    data_file = st.file_uploader("Upload Data File", type=['csv', 'xlsx'])

    if universe_file and data_file:
        try:
            with st.spinner("Reading and cleaning files..."):
                universe_df = read_universe_file(universe_file)
                data_df = preprocess_data_file(read_file(data_file))

            st.header("Matching Logic")
            industry_cols_available = [col for col in ['Industry (Name)', 'Industry (Code)'] if col in data_df.columns]
            if not industry_cols_available:
                st.error("Could not find a usable Industry column in the Data File (expected 'D7' or 'HidD7_2').")
                return

            industry_choice = st.selectbox(
                "Select the Industry field from your Data File to match against 'Sector Groups' in the Universe File:",
                options=industry_cols_available
            )
            
            with st.spinner("Analyzing quotas and finding excess responses..."):
                excess_df, fulfillment_df = process_files(data_df, universe_df, industry_choice)

            st.header("Results")
            
            st.subheader("Excess Responses")
            if not excess_df.empty:
                st.dataframe(excess_df)
                st.download_button("Download Excess Responses as CSV", excess_df.to_csv(index=False).encode('utf-8'), "excess_responses.csv", "text/csv")
            else:
                st.success("✅ No excess responses found.")

            st.subheader("Quota Fulfillment Statistics")
            st.dataframe(fulfillment_df)
            st.download_button("Download Quota Fulfillment Stats as CSV", fulfillment_df.to_csv(index=False).encode('utf-8'), "quota_fulfillment_stats.csv", "text/csv")

        except Exception as e:
            st.error(f"An error occurred: {e}")

if __name__ == "__main__":
    main()