"""Locally maintained symptom taxonomy and candidate guidance.

These are reported symptoms, not verified diagnoses. Entries are deliberately
specific; unrecognized or ambiguous reports stay on the local clarification path.
"""
from dataclasses import dataclass
import re

from app.services.voice_problem_language import (informational_question, problem_text, resource_concern, symptom_clauses)


@dataclass(frozen=True)
class Scenario:
    id: str
    app: str
    pattern: str
    possible_cause: str
    heading: str
    check: str
    result: str
    followup: str


# Specific symptoms precede broad ones. All text is maintained locally, never
# supplied by the model. Checks are read-only; system changes require review.
SPECS = (
    Scenario("python_multiple", "Python", r"multiple (?:python |interpreter )?(?:versions|installations)|wrong (?:python )?version|different (?:python )?versions",
             "Different interpreters may be selected in different applications.",
             "Compare selected interpreters", "Check the interpreter selected in the editor and compare it with the version used in the terminal.",
             "The selected interpreter and version are identified.", "Review the intended lab interpreter with the assistant and retry the task in that environment."),
    Scenario("python_packages", "Python", r"no module named|module not found|modulenotfounderror|importerror|missing (?:package|module|dependency)|import error|cannot import|(?:package|dependency) installation (?:failed|error)",
             "The package may be absent from the selected interpreter or the import may be incorrect.",
             "Check the project environment", "Inspect the exact import error and compare the selected interpreter with the project environment. Check the project's dependency instructions.",
             "The failing import and intended environment are identified.", "Select the approved project interpreter if the current one differs, then retry the import. Ask the assistant to review the dependency list if it still fails."),
    Scenario("python_venv", "Python", r"venv|virtual environment|activation",
             "The selected virtual environment may differ from the intended one.",
             "Inspect the virtual environment", "Check the project instructions and identify the environment selected in the editor. Note the activation error and compare the intended environment with the terminal.",
             "The intended environment is identified.", "If the approved environment is available in the editor, select it and open a fresh terminal. Retry the project. Ask the assistant if activation still fails."),
    Scenario("python_interpreter", "Python", r"(?:wrong|incorrect|unexpected) interpreter|interpreter (?:is )?(?:wrong|incorrect|not selected)",
             "The editor may point to a different interpreter.",
             "Inspect interpreter selection", "Open the editor's interpreter selector and compare the selected environment with the project instructions.",
             "The current selection is visible.", "Select the interpreter named in the approved project instructions if available. Reopen the project and retry. Ask the assistant if the selection is unclear."),
    Scenario("python_install", "Python", r"(?:installation|installer) (?:failed|fails|error)|(?:failed|fails|unable) to install|(?:cannot|could not) install|install(?:ing)? python.*(?:fail|error)",
             "The installer may have reported a platform or permission problem.",
             "Inspect the Python installation error", "Read the first installer error and compare the package with the lab's approved platform instructions.",
             "The installer and failure stage are identified.", "Ask the authorized assistant to review the approved installer before retrying."),
    Scenario("python_missing", "Python", r"not installed|isn't installed|no python installation",
             "Python may be absent or not available in the current environment.",
             "Check Python availability", "Check the lab software inventory and the interpreter available in the terminal. A missing command alone does not prove Python is absent.",
             "The available interpreter or missing evidence is identified.", "Ask the assistant to verify the approved Python installation before making changes."),
    Scenario("python_path", "Python", r"(?:not|isn't|wasn't) recogni[sz]ed|(?:does not|doesn't|did not|didn't|cannot) recogni[sz]e|command not found|(?:python|interpreter) (?:is )?not found|\bpath\b",
             "The terminal may not find the intended interpreter through its search path.",
             "Inspect terminal interpreter access", "Open a fresh terminal and check whether the intended Python interpreter is available. Compare with the lab's approved interpreter.",
             "The interpreter version or command error is visible.", "Ask the assistant to review the interpreter and PATH selection, then retry from a fresh terminal."),
    Scenario("python_start", "Python", r"crash|not (?:working|starting|opening|launching)|fails? to (?:run|start|launch)|traceback|getting an error",
             "The startup error may identify an interpreter or project configuration issue.",
             "Inspect the Python error", "Review the first relevant error in the terminal and note whether it occurs before the project loads.",
             "The failing stage and error are identified.", "Compare the selected interpreter with the project instructions and ask the assistant to review the error."),
    Scenario("mysql_install", "MySQL", r"(?:installation|installer) (?:failed|fails|error)|(?:failed|fails|unable) to install|(?:cannot|could not) install",
             "The approved installer may not match the platform or access policy.",
             "Inspect the MySQL installation error", "Read the first installer error and compare the package and platform with the approved lab instructions.",
             "The installer and failure stage are identified.", "Ask the authorized assistant to review the approved installer before retrying."),
    Scenario("mysql_auth", "MySQL", r"access (?:was )?denied|authentication (?:has )?(?:failed|failure|error|rejected|is failing)|(?:failed|invalid) authentication|login fail|sign.in fail",
             "Account access or connection settings may be involved.",
             "Inspect the access error", "Note the error category and whether the client reaches the server. Compare the selected saved connection with the approved one. Do not share account secrets.",
             "The access error is distinguished from a connection error.", "If the approved saved connection differs, select it and retry once. Ask the authorized database assistant to review account access if it is still denied."),
    Scenario("mysql_service", "MySQL", r"\bservice\s+(?:(?:is|was|keeps|will)\s+)?(?:stopp(?:ed|ing)?|fail(?:ed|ing|s)?|not\s+(?:start(?:ing)?|running)|won't\s+start|unavailable)\b|(?:not starting|failed to start)\s+(?:the )?service\b",
             "The database service may be stopped or unable to start.",
             "Inspect the database service", "Open the system service viewer and inspect the MySQL service state if it is listed.",
             "The service state or absence of a matching entry is visible.", "Ask an authorized assistant to review the service logs before any service changes."),
    Scenario("mysql_connection", "MySQL", r"(?:cannot|could not|will not|does not|unable to) connect|can't connect|connection (?:(?:is|was) )?(?:refused|failed|failure|error|timed out)|not connecting",
             "The server, client endpoint or network path may be unavailable.",
             "Inspect connection settings", "Compare the client host and port with the approved lab configuration. Note the error without sharing secrets.",
             "The endpoint settings and error category are identified.", "Ask the assistant to verify service availability and the approved endpoint, then retry."),
    Scenario("mysql_client", "MySQL", r"not (?:opening|launching|working)|(?:won't|cannot|can't|unable to|fails to) (?:open|launch|start)|crash",
             "The client application may fail independently of the database service.",
             "Inspect the client launch", "Open the usual MySQL client from the application menu and note any launch error. Check whether the error occurs before connecting.",
             "The client launch stage is identified.", "Ask the assistant to review the client error and retry the approved launcher."),
    Scenario("java_install", "Java", r"(?:installation|installer) (?:failed|fails|error)|(?:failed|fails|unable) to install",
             "The JDK installer may not match the approved platform or access policy.",
             "Inspect the JDK installation error", "Read the first installer error and compare the package with the approved JDK instructions.",
             "The installer failure is identified.", "Ask an authorized assistant to review the installer before retrying."),
    Scenario("java_build", "Java", r"syntax error|compilation error|compile error|cannot find symbol|incompatible types",
             "The source or project dependencies may not match the selected build configuration.",
             "Inspect the Java build error", "Read the first compiler error and compare the source and project dependencies with the lab instructions.",
             "The first failing source or dependency is identified.", "Ask the assistant to review the build configuration, then retry the same build."),
    Scenario("java_jdk", "Java", r"(?:javac|jdk|compiler)\s+(?:(?:is|was)\s+)?(?:not (?:found|installed|available|recogni[sz]ed|(?:in|on) (?:the )?path)|missing|unavailable)|(?:cannot|can't|unable to)\s+(?:find|locate)\s+(?:the )?(?:javac|jdk|compiler)|command not recogni[sz]ed",
             "The JDK compiler may be missing from the selected environment or search path.",
             "Inspect the JDK compiler", "Check which JDK the project or editor expects and compare it with the terminal compiler availability.",
             "The intended JDK and compiler availability are identified.", "Compare the compiler with the JDK selected for the project. Select the approved JDK in the editor if available, then retry the build. Ask the assistant if the compiler remains unavailable."),
    Scenario("java_launch", "Java", r"not (?:opening|starting|launching|running|open|start|launch|run)|fails? to (?:run|start|launch)|runtime (?:error|fail(?:ed|ure|s)?)|exception|crash|getting an error",
             "The runtime or project configuration may differ from the build environment.",
             "Inspect the Java launch error", "Read the first relevant runtime error and compare the project runtime with the configured JDK.",
             "The runtime error and selected JDK are identified.", "Ask the assistant to review the project launch configuration and retry."),
    Scenario("cpp_build", "C++", r"syntax error|compilation error|linker error|undefined reference|build error",
             "The source, linked libraries or build configuration may differ from the project requirements.",
             "Inspect the C++ build error", "Read the first compiler or linker error and compare the selected build configuration with the lab instructions.",
             "The failing build stage is identified.", "Ask the assistant to review the source and approved libraries, then retry the build."),
    Scenario("cpp_compiler", "C++", r"compiler|g\+\+|not (?:found|recognized|recognised)|compil|build fail",
             "The build may select a different compiler or toolchain.",
             "Inspect the C++ toolchain", "Check the project's selected C++ compiler and the first build error. Compare the toolchain with the lab instructions.",
             "The selected compiler and failing build stage are identified.", "Ask the assistant to review the toolchain configuration, then retry the same build."),
    Scenario("c_build", "C", r"syntax error|compilation error|linker error|undefined reference|build error",
             "The source or build configuration may not match the project requirements.",
             "Inspect the C build error", "Read the first compiler or linker error and compare the selected build configuration with the lab instructions.",
             "The failing build stage is identified.", "Ask the assistant to review the source and approved libraries, then retry the build."),
    Scenario("c_compiler", "C", r"compiler|compil|build fail|gcc|not (?:found|recognized|recognised)",
             "The selected C compiler or build configuration may be unavailable.",
             "Inspect the C toolchain", "Check the project build settings and the first compiler error. Compare the selected toolchain with the lab instructions.",
             "The failing compiler or build stage is identified.", "Select the approved project build preset if it differs from the current one. Retry the build and ask the assistant if the compiler remains unavailable."),
    Scenario("javascript_error", "JavaScript", r"syntax error|typeerror|referenceerror|error|not working|fail",
             "The script or its runtime environment may differ from the project configuration.",
             "Inspect the JavaScript error", "Read the first error in the usual browser or project console. Note the source location without sharing private data.",
             "The error type and failing stage are identified.", "Compare the runtime with the project instructions. Ask the assistant to review the source if the error persists."),
    Scenario("node_install", "Node.js", r"(?:installation|installer) (?:failed|fails|error)|(?:failed|fails|unable) to install|(?:cannot|could not) install",
             "The approved installer may not match the platform or access policy.",
             "Inspect the Node.js installation error", "Read the first installer error and compare the package and platform with the approved lab instructions.",
             "The installer and failure stage are identified.", "Ask the authorized assistant to review the approved installer before retrying."),
    Scenario("node_runtime", "Node.js", r"not (?:found|recognized|recognised|working|starting)|fails? to (?:run|start)|error|\bpath\b",
             "The terminal may select an unexpected Node.js runtime.",
             "Inspect Node.js availability", "Open a fresh terminal and check the runtime selected for the project against the lab instructions.",
             "The runtime selection or command error is identified.", "Ask the assistant to review the intended runtime and retry the project."),
    Scenario("npm_packages", "npm", r"error|fail|missing|not (?:found|recognized|working)|dependency",
             "The package manager or project dependencies may not match the project requirements.",
             "Inspect package manager output", "Review the first package manager error and compare the project manifest and lockfile with the lab instructions.",
             "The failing package operation is identified.", "Ask the assistant to review the approved dependency versions before retrying."),
    Scenario("postgres_service", "PostgreSQL", r"service\s+(?:(?:is|was|keeps)\s+)?(?:stopp(?:ed|ing)?|fail(?:ed|ing|s)?|not\s+(?:start(?:ing)?|running)|unavailable)|(?:failed|fails?) to start",
             "The database service may be stopped or its startup may have failed.",
             "Inspect PostgreSQL service state", "Use the system service viewer to check the PostgreSQL service state if available.",
             "The service state is visible or the service cannot be identified.", "Ask an authorized assistant to review the service logs before any changes."),
    Scenario("postgres_connection", "PostgreSQL", r"connect|authentication|access denied",
             "The client endpoint or database access settings may be involved.",
             "Inspect PostgreSQL connection details", "Compare the client endpoint with the approved lab configuration and note the error category without sharing secrets.",
             "The connection and access error category is identified.", "Use the approved saved connection if available. If it still fails, ask the database assistant to review the endpoint and service state."),
    Scenario("mongodb_service", "MongoDB", r"service\s+(?:(?:is|was|keeps)\s+)?(?:stopp(?:ed|ing)?|fail(?:ed|ing|s)?|not\s+(?:start(?:ing)?|running)|unavailable)|(?:failed|fails?) to start",
             "The service or client connection configuration may be involved.",
             "Inspect MongoDB availability", "Check the usual service viewer and note the client error category. Do not share connection strings containing secrets.",
             "The service state and client error are distinguished.", "Compare the client with the approved saved connection. If the service is not available or the error persists, ask the database assistant to review it."),
    Scenario("mongodb_connection", "MongoDB", r"cannot connect|can't connect|connection (?:(?:is|was) )?(?:refused|failed|failure|error|timed out)|not connecting|authentication (?:failed|failure|error)|access denied",
             "The client endpoint, service state or access settings may be involved.",
             "Inspect MongoDB connection details", "Compare the client endpoint with the approved saved connection and note the error category without sharing secrets.",
             "The connection error and intended endpoint are identified.", "Retry the approved saved connection if it differs. Ask the database assistant to review persistent errors."),
    Scenario("database_connection", "Database", r"connect|connection|authentication|access denied",
             "The approved database endpoint, service or account access may need review.",
             "Inspect the database connection", "Identify the database product and compare the client endpoint with the approved lab configuration. Note the error category only.",
             "The product and error category are identified.", "Ask the database assistant to review the service and access settings, then retry."),
    Scenario("sqlite_query", "SQLite", r"error|locked|not (?:working|opening|found)|fail|permission|read.only",
             "The database may be in use or the file access settings may differ from expectations.",
             "Inspect the SQLite error", "Note the exact error category and whether another approved application is using the database. Avoid opening a different copy as a fix.",
             "The access or query error is identified.", "Ask the assistant to review file access and concurrent use, then retry the intended operation."),
    Scenario("jupyter_install", "Jupyter", r"(?:installation|installer) (?:failed|fails|error)|(?:failed|fails|unable) to install|(?:cannot|could not) install",
             "The approved installer may not match the platform or access policy.",
             "Inspect the Jupyter installation error", "Read the first installer error and compare the package and platform with the approved lab instructions.",
             "The installer and failure stage are identified.", "Ask the authorized assistant to review the approved installer before retrying."),
    Scenario("jupyter_start", "Jupyter", r"not (?:launching|starting|opening)|(?:won't|unable to|cannot|can't|fails? to) (?:launch|start|open)|error",
             "The notebook launcher or selected Python environment may be involved.",
             "Inspect the notebook launch", "Open the usual notebook launcher and note whether an error appears before the browser opens.",
             "The failing launch stage is identified.", "Ask the assistant to compare the notebook environment with the project instructions and retry."),
    Scenario("numpy_import", "NumPy", r"import|module|missing|error|not (?:working|found|installed)",
             "The selected Python environment may not contain the expected NumPy package.",
             "Inspect the NumPy environment", "Compare the interpreter selected in the project with the environment named in the lab instructions. Note the import error.",
             "The interpreter and import error are identified.", "Ask the assistant to review the project's dependency versions and retry the import."),
    Scenario("pandas_import", "Pandas", r"import|module|missing|error|not (?:working|found|installed)",
             "The selected Python environment may not contain the expected Pandas package.",
             "Inspect the Pandas environment", "Compare the interpreter selected in the project with the environment named in the lab instructions. Note the import error.",
             "The interpreter and import error are identified.", "Ask the assistant to review the project's dependency versions and retry the import."),
    Scenario("conda_env", "Anaconda", r"environment|not (?:working|opening|starting|found)|error|fail",
             "The selected Conda environment may differ from the project environment.",
             "Inspect the Conda environment", "Check the environment selected in the usual launcher and compare it with the project instructions.",
             "The selected environment is identified.", "Select the approved environment in the launcher if it is available. Retry the project and ask the assistant if the environment remains unclear."),
    Scenario("pip_packages", "pip", r"error|fail|not (?:found|recognized|recognised|working)|missing",
             "The package tool may target a different Python environment.",
             "Inspect the package tool environment", "Compare the selected Python interpreter with the project environment and note the first package tool error.",
             "The intended interpreter and failure stage are identified.", "Use the project interpreter named in the lab instructions. Retry the check in that environment and ask the assistant to review any remaining error."),
    Scenario("vscode_install", "VS Code", r"(?:installation|installer) (?:failed|fails|error)|(?:failed|fails|unable) to install|(?:cannot|could not) install",
             "The approved installer may not match the platform or access policy.",
             "Inspect the VS Code installation error", "Read the first installer error and compare the package and platform with the approved lab instructions.",
             "The installer and failure stage are identified.", "Ask the authorized assistant to review the approved installer before retrying."),
    Scenario("vscode_launch", "VS Code", r"not (?:opening|launching|working|responding)|crash|error|fails? to (?:open|start|launch)",
             "The editor, extension or project settings may be involved.",
             "Inspect the editor launch", "Open VS Code from the application menu and note the first error or the point where the editor stops.",
             "The editor and project launch stages are distinguished.", "Try opening the editor without the project. If that works, reopen the approved project and compare the result. Ask the assistant to review project settings if it fails again."),
    Scenario("git_operation", "Git", r"error|fail|not (?:found|recognized|recognised|working)|permission",
             "The Git tool, repository access or operation settings may be involved.",
             "Inspect the Git operation", "Note the operation and error category. Check the repository location against the lab instructions without sharing private connection details.",
             "The failing operation is identified.", "Check that the intended repository is open. For an access error, ask the authorized owner to review access before retrying."),
    Scenario("package_manager", "Package Manager", r"error|fail|not (?:found|working|recognized|recognised)",
             "The package tool may be unavailable or configured for a different environment.",
             "Inspect the package tool", "Identify the package manager and review the first error against the lab's approved package instructions.",
             "The tool and failure stage are identified.", "Compare the selected package source with the lab instructions. Ask the assistant to review any mismatch before retrying."),
    Scenario("gcc_compiler", "GCC", r"error|fail|compiler|not (?:found|recognized|recognised|working)",
             "The selected compiler may differ from the toolchain expected by the project.",
             "Inspect the GCC toolchain", "Review the selected compiler and first build error against the project instructions.",
             "The compiler selection and error are identified.", "Ask the assistant to review the approved toolchain, then retry the build."),
    Scenario("dns_resolution", "DNS", r"fail|error|not (?:resolv|found)|cannot resolve|can't resolve",
             "Name resolution or the requested name may be incorrect.",
             "Inspect name resolution", "Compare the resource name with the approved lab address. Check the network indicator and whether another approved resource opens.",
             "The requested name and current network settings are identified.", "If the name differs, retry the approved address. If it still fails, ask the network assistant to review name resolution. A failed lookup alone does not establish a network outage."),
    Scenario("wifi_connection", "Wi-Fi", r"not (?:working|connecting|detected)|cannot connect|can't connect|disconnect|error|fail",
             "The device may be disconnected or unable to reach the intended resource.",
             "Inspect the Wi-Fi connection", "Check the Wi-Fi indicator and the selected approved network in system settings. Test the intended lab resource.",
             "The connection state and resource result are visible.", "If disconnected, select the approved lab network and retry the intended resource. Ask the network assistant if the connection still fails."),
    Scenario("ethernet_connection", "Ethernet", r"not (?:working|connecting|detected)|cannot connect|can't connect|disconnect|error|fail",
             "The cable, adapter or network configuration may be involved.",
             "Inspect the Ethernet connection", "Check the external cable seating and the operating system's network connection indicator.",
             "The link state is visible.", "Ask the network assistant to review the approved connection and retry the intended resource."),
    Scenario("ip_configuration", "IP configuration", r"error|fail|invalid|conflict|not (?:working|assigned)",
             "The current address configuration may differ from the approved network settings.",
             "Inspect address settings", "Open network settings and compare the current connection details with the lab's approved configuration.",
             "The address configuration is visible for review.", "Ask the network assistant to review the settings before changing any address values."),
    Scenario("network_connection", "Network", r"not (?:working|connecting)|cannot connect|can't connect|connectivity|down|error|fail",
             "The intended resource or connection path may be unavailable; the cause is not established.",
             "Inspect the network connection", "Check the connection indicator and whether the intended approved resource opens. Note the exact error.",
             "The affected resource and connection state are identified.", "Ask the network assistant to review the issue. One failed resource does not establish a router or internet failure."),
    Scenario("keyboard_input", "Keyboard", r"not (?:working|responding|detected)|unresponsive|fail|error",
             "The keyboard connection or input selection may be involved.",
             "Inspect keyboard input", "Check the external connection and try typing in a harmless text field. Check the selected keyboard layout.",
             "Input behavior and layout are visible.", "Ask the assistant to review the keyboard if it still does not respond."),
    Scenario("mouse_input", "Mouse", r"not (?:working|responding|detected)|unresponsive|fail|error",
             "The mouse connection or input surface may be involved.",
             "Inspect mouse input", "Check the external connection and try the mouse on a suitable surface. Observe the pointer in a safe window.",
             "Pointer behavior is visible.", "Ask the assistant to review the device if the pointer still does not respond."),
    Scenario("display_output", "Display", r"flicker|blank|no signal|not (?:working|detected|displaying)|error",
             "The display input selection or external connection may be involved.",
             "Inspect the display connection", "Check the display power indicator, selected input and external cable seating. Do not open the equipment.",
             "The display input and connection state are visible.", "Ask the assistant to review the display if the image remains unstable."),
    Scenario("usb_device", "USB", r"not (?:working|detected|recognized|recognised)|error|fail",
             "The port or attached device may not be recognized.",
             "Inspect the USB connection", "Check the external connection and whether the device appears in system settings. Do not disconnect active storage.",
             "The device recognition state is visible.", "If safe to disconnect, use the system's safe removal procedure before trying an approved port. Ask the assistant if the device remains unrecognized."),
    Scenario("audio_device", "Audio", r"not (?:working|detected|playing|recording)|no sound|error|fail",
             "The selected audio device or output level may be involved.",
             "Inspect audio settings", "Check the selected input or output device and its level in system sound settings. Use the built-in test if available.",
             "The selected device and test result are visible.", "Select the intended approved device in sound settings and repeat the built in test. Ask the assistant if the test still fails."),
    Scenario("storage_device", "Storage", r"not (?:detected|recognized|recognised|working)|disconnect|unavailable|device fail",
             "The storage device or its connection may need review.",
             "Inspect storage device visibility", "Check whether the device appears in system storage settings. Inspect external connections only if the device can be safely handled.",
             "The device visibility is identified.", "If the device remains unavailable, ask the assistant to review it before further use. Do not attempt internal repair."),
    Scenario("storage_space", "Storage", r"full|low|space|warning|not (?:working|detected)|fail",
             "Available space or storage device health may need review.",
             "Inspect storage availability", "Open system storage settings and note the available space and any warning. Do not remove files to diagnose the issue.",
             "The available space and warning are identified.", "Ask the assistant to review the storage warning and approved options before any changes."),
    Scenario("permission_access", "File permissions", r"denied|permission|access|not (?:working|allowed)",
             "The account may lack the required access to the intended resource.",
             "Inspect the access error", "Check the resource location and error category against the lab's access policy. Do not change permissions.",
             "The denied operation and resource type are identified.", "Ask the authorized owner to review the access policy, then retry if access is granted."),
    Scenario("environment_config", "Environment", r"\bpath\b|variable|not (?:working|found)|error",
             "The application may use a different environment configuration.",
             "Inspect environment selection", "Identify the application and compare its selected environment with the approved project instructions. Do not share environment values.",
             "The intended configuration is identified.", "Ask the assistant to review the relevant settings before making changes."),
    Scenario("application_install", "Application", r"(?:installation|installer) (?:failed|fails|error)|(?:failed|fails|unable) to install|(?:cannot|could not) install",
             "The approved installer may not match the platform or access policy.",
             "Inspect the Application installation error", "Read the first installer error and compare the package and platform with the approved lab instructions.",
             "The installer and failure stage are identified.", "Ask the authorized assistant to review the approved installer before retrying."),
    Scenario("application_launch", "Application", r"not (?:opening|launching|starting|working)|(?:fails? to|unable to|cannot|can't) (?:open|launch|start)|crash|error",
             "The application or its configuration may need review.",
             "Inspect the application error", "Open the usual application launcher and note the first error or the stage where it stops.",
             "The failure stage is identified.", "Ask the assistant to review the application and its approved configuration."),
    Scenario("os_startup", "Operating system", r"not (?:starting|booting|loading)|(?:fails? to|cannot|can't) (?:start|boot|log in)|startup error|boot error",
             "The startup stage or a connected peripheral may need review.",
             "Inspect the startup stage", "Note the last visible startup screen and any error. Check external power and display connections without opening the computer.",
             "The visible startup stage is identified.", "Ask the authorized assistant to review startup before using recovery tools."),
    Scenario("cpu_usage", "CPU", r"high|excessive|warning|pressure|saturat",
             "A running workload may be using processor time.",
             "Inspect processor usage", "Open Task Manager on Windows, Activity Monitor on macOS or the desktop system monitor on Linux. Compare processor usage with the active workload.",
             "The current usage and busy applications are visible.", "Repeat the observation when the workload is idle. Ask the assistant before closing lab applications."),
    Scenario("ram_usage", "RAM", r"high|excessive|warning|pressure|saturat",
             "The active workload may be using most available memory.",
             "Inspect memory usage", "Open Task Manager on Windows, Activity Monitor on macOS or the desktop system monitor on Linux. Check available memory and the active workload.",
             "The current memory usage is visible.", "Compare usage after the workload completes. Ask the assistant to review persistent pressure."),
    Scenario("service_availability", "System service", r"stopp|not (?:running|starting|working)|fail|unavailable",
             "The requested service may be stopped or its startup may have failed.",
             "Inspect service availability", "Open the operating system's service viewer if available and identify the exact approved service.",
             "The service state is identified or remains unknown.", "Ask an authorized assistant to review the service log before any changes."),
    Scenario("scikit_import", "Scikit-learn", r"import|module|missing|error|not (?:found|working|installed)",
             "The selected Python environment may not contain the expected package.",
             "Inspect the learning environment", "Compare the project interpreter with the lab environment and note the import error.",
             "The selected interpreter and import error are identified.", "Select the approved project interpreter in the editor if it differs. Retry the import and ask the assistant to review dependency versions if it still fails."),
    Scenario("autocad_launch", "AutoCAD", r"not (?:opening|launching|starting|working)|crash|error|fails? to (?:open|start|launch)",
             "The application configuration or graphics environment may need review.",
             "Inspect the AutoCAD launch", "Open the approved AutoCAD launcher and note whether the issue occurs before opening a drawing. Avoid sharing drawing files.",
             "The launch stage and error are identified.", "Try the approved launcher without opening a drawing. If it opens, compare with the original launch. Ask the assistant to review the supported configuration if it still fails."),
    # Platform-neutral alternatives for legacy Windows procedures.
    Scenario("python_command_access", "Python", r"(?!)",
             "The terminal may not select the intended Python interpreter.",
             "Inspect interpreter access", "Compare the interpreter in the project instructions with the one available in a fresh terminal.",
             "The interpreter version or command error is identified.", "Ask the assistant to review the intended interpreter and search path, then retry from a fresh terminal."),
    Scenario("mysql_service_check", "MySQL", r"(?!)",
             "The service may be stopped or its startup may have failed.",
             "Inspect MySQL service state", "Identify how the lab manages the MySQL server. Review its service state using the approved system service viewer or deployment instructions.",
             "The service state or missing evidence is identified.", "Ask an authorized assistant to review the service log before any changes."),
    Scenario("jupyter_environment", "Jupyter", r"(?!)",
             "The launcher may use a different Python environment from the project.",
             "Inspect the notebook environment", "Open the usual notebook launcher and note the first error. Compare its selected environment with the lab instructions.",
             "The launch stage and selected environment are identified.", "Ask the assistant to review the notebook environment, then retry the approved launcher."),

)


FAULT_CUE = re.compile(
    r"\b(?:not|isn't|doesn't|won't|cannot|can't|unable|fails?|failed|failure|error|crash(?:es|ing)?|"
    r"missing|wrong|incorrect|unexpected|multiple|different|denied|refused|locked|unresponsive|high|no module|typeerror|referenceerror|modulenotfounderror|importerror|timed out|failing|broken|stuck|"
    r"flickering|blank|full|low|warning|disconnect(?:ed|ing)?|unavailable|undetected|no sound|no signal)\b", re.I)


def _mentions(text: str) -> set[str]:
    found = {name for name, pattern in APPLICATIONS if re.search(pattern, text, re.I)}
    found -= {"Application", "Environment", "File permissions", "System service", "Network", "Operating system", "Database"}
    if found & {"Jupyter", "NumPy", "Pandas", "pip", "Anaconda", "Scikit-learn"}:
        found.discard("Python")
    if "Node.js" in found:
        found.discard("JavaScript")
    return found


def classify(application: str | None, text: str) -> str | None:
    if informational_question(text):
        return None
    clean = problem_text(text)
    if application in {"CPU", "RAM"} and not resource_concern(clean):
        return None
    first_fault = FAULT_CUE.search(clean)
    if first_fault and len(_mentions(clean[:first_fault.start()])) > 1:
        return None  # Shared predicate: "Python and MySQL are not working".
    clauses = [c for c in symptom_clauses(clean) if FAULT_CUE.search(c)]
    if not clauses:
        return None
    # Only negative clauses identify the affected product. A successful check
    # elsewhere in the report must not override the failing operation.
    active_apps = set().union(*(_mentions(c) for c in clauses))
    if len(active_apps) > 1 or (active_apps and application not in active_apps
                               and application not in {"CPU", "RAM", "Network", "Environment",
                                                       "File permissions", "System service", "Database",
                                                       "Operating system", "Application"}):
        return None
    if not active_apps and len(_mentions(clean)) > 1:
        return None
    matches = set()
    for clause in clauses:
        for spec in SPECS:
            if spec.app == application and re.search(spec.pattern, clause, re.I):
                matches.add(spec.id)
                break
    # Two independent failures need clarification rather than an arbitrary
    # procedure. Repeated descriptions of the same failure are fine.
    return next(iter(matches)) if len(matches) == 1 else None


def ambiguous_report(text: str) -> bool:
    clean = problem_text(text)
    first = FAULT_CUE.search(clean)
    if first and len(_mentions(clean[:first.start()])) > 1:
        return True
    clauses = [c for c in symptom_clauses(clean) if FAULT_CUE.search(c)]
    active = set().union(*(_mentions(c) for c in clauses))
    return len(active) > 1 or (len(clauses) > 1 and classify(detect_application(text), text) is None)


BY_ID = {spec.id: spec for spec in SPECS}

# Specific products precede their platforms and generic resource words.
APPLICATIONS = (
    ("MySQL", r"\b(?:my\s*sql|mysqld)\b"),
    ("PostgreSQL", r"\b(?:postgresql|postgres|psql)\b"),
    ("MongoDB", r"\b(?:mongodb|mongod)\b"),
    ("SQLite", r"\bsqlite(?:3)?\b"),
    ("Jupyter", r"\bjupyter\b"),
    ("NumPy", r"\bnumpy\b"), ("Pandas", r"\bpandas\b"),
    ("Scikit-learn", r"\b(?:scikit[- ]?learn|sklearn)\b"),
    ("Anaconda", r"\b(?:anaconda|conda)\b"), ("pip", r"\bpip(?:3)?\b"),
    ("VS Code", r"\b(?:vs code|vscode|visual studio code)\b"),
    ("AutoCAD", r"\bautocad\b"), ("Git", r"\bgit\b"),
    ("C++", r"\b(?:c\+\+|g\+\+)(?=\W|$)"),
    ("GCC", r"\bgcc\b"), ("C", r"\bc (?:compiler|compilation|build|language)\b"),
    ("Node.js", r"\bnode(?:\.js|js)\b"),
    ("JavaScript", r"\bjavascript\b"), ("npm", r"\bnpm\b"),
    ("Java", r"\b(?:java|jdk|javac)\b"), ("Python", r"\bpython\b"),
    ("DNS", r"\bdns\b"), ("Wi-Fi", r"\bwi[ -]?fi\b"),
    ("Ethernet", r"\bethernet\b"), ("IP configuration", r"\bip (?:configuration|address|config)\b"),
    ("Network", r"\b(?:network|internet)\b"),
    ("Keyboard", r"\bkeyboard\b"), ("Mouse", r"\bmouse\b"),
    ("Display", r"\b(?:monitor|display|screen)\b"), ("USB", r"\busb\b"),
    ("Audio", r"\b(?:audio|sound|speakers?|microphone)\b"),
    ("Storage", r"\b(?:disk|storage|drive)\b"), ("CPU", r"\b(?:cpu|processor)\b"),
    ("RAM", r"\b(?:ram|memory)\b"),
    ("System service", r"\b(?:system|background|windows) service\b"),
    ("Database", r"\bdatabase\b"),
    ("File permissions", r"\b(?:file permissions?|access denied|permission denied)\b"),
    ("Environment", r"\b(?:environment variables?|path configuration)\b"),
    ("Package Manager", r"\b(?:package manager|homebrew|winget|apt)\b"),
    ("Operating system", r"\b(?:windows|macos|mac os|linux|ubuntu|debian)\b"),
    ("Application", r"\b(?:application|app)\b"),
)


def detect_application(text: str) -> str | None:
    active = set().union(*(_mentions(c) for c in symptom_clauses(text) if FAULT_CUE.search(c)))
    if len(active) == 1:
        return next(iter(active))
    return next((name for name, pattern in APPLICATIONS if re.search(pattern, text, re.I)), None)


def procedure_for_system(scenario: str, system: str) -> str:
    if system in {"macos", "linux"}:
        return {"python_path": "python_command_access", "mysql_service": "mysql_service_check",
                "jupyter_start": "jupyter_environment"}.get(scenario, scenario)
    return scenario


def platform_family(value: str | None) -> str:
    value = (value or "").casefold()
    families = [name for pattern, name in (
        (r"\bwindows\b", "windows"), (r"\b(?:macos|mac os|darwin|os x)\b", "macos"),
        (r"\b(?:linux|ubuntu|debian|fedora)\b", "linux")) if re.search(pattern, value)]
    return families[0] if len(families) == 1 else "unknown"


def context_platform(text: str, stored_os: str | None) -> str:
    declared, reported = platform_family(stored_os), platform_family(text)
    mentions_os = re.search(r"\b(?:windows|macos|mac os|darwin|os x|linux|ubuntu|debian|fedora)\b", text, re.I)
    negated_os = re.search(r"\b(?:not|isn.t|non|no)\s+(?:on\s+)?(?:windows|macos|mac os|darwin|os x|linux|ubuntu|debian|fedora)\b", text, re.I)
    if negated_os or (mentions_os and reported == "unknown") or (stored_os and declared == "unknown"):
        return "unknown"
    if declared != "unknown" and reported != "unknown" and declared != reported:
        return "unknown"
    return declared if declared != "unknown" else reported
